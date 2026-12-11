const STOP = 25;
const MINUTE = 60_000;
const SLIP = .25;
const EPSILON = 1e-9;
const BASE = { slip: 0, hourlyBps: 0 };
const STRESS = { slip: 2, hourlyBps: .05 };

function walk(bars, start, side, target, flat, geometry, anchorLevels = false) {
  const entry = side * bars[start][2] + SLIP;
  const reference = anchorLevels ? side * geometry.ref : entry;
  const stop = reference - (geometry?.stop ?? STOP);
  const finish = reference + (geometry?.target ?? target);
  // A late market fill cannot enter past either side of the original bracket.
  if (entry <= stop || entry >= finish || (anchorLevels && side * bars[start][2] <= stop)) return null;
  const fill = bars[start][0];
  let adverse = 0;
  let peakGain = 0;
  const marks = [];
  for (let i = start; i < bars.length; i++) {
    const [stamp, minute, open, high, low, close] = bars[i];
    if (stamp !== fill + (i - start) * MINUTE || minute > flat) return null;
    const opening = side * open;
    const good = side > 0 ? high : -low;
    const bad = side > 0 ? low : -high;
    const stopped = bad <= stop;
    const hit = good >= finish;
    const flatExit = minute === flat;
    const exit = stopped ? Math.min(stop, opening) - SLIP
      : hit ? finish : flatExit ? side * close - SLIP : null;
    const best = Math.max(0, (stopped ? opening : Math.min(good, finish)) - entry);
    const worst = Math.max(0, entry - (stopped ? exit : bad), exit === null ? 0 : entry - exit);
    peakGain = Math.max(peakGain, best);
    adverse = Math.max(adverse, worst);
    marks.push([best, worst, entry - opening]);
    if (exit !== null) {
      return { fill, exit: stamp, price: Math.abs(entry), stopDistance: entry - stop, gross: exit - entry, adverse, peakGain, marks };
    }
  }
  return null;
}

function markets(sessions, targets, multiples = []) {
  return sessions.map(({ date, signals, bars, flat }) => {
    const byTime = new Map(bars.map(([stamp], index) => [stamp, index]));
    return { date, signals: signals.flatMap(([engine, side, stamp, source, geometry]) => {
      if (!byTime.has(stamp)) return [];
      const start = byTime.get(stamp);
      const minute = bars[start][1];
      const outcomes = Object.fromEntries(targets.map((target) => [target, walk(bars, start, side, target, flat)]));
      if (Object.values(outcomes).some((outcome) => outcome === null)) return [];
      if (geometry) {
        outcomes.levels = walk(bars, start, side, null, flat, geometry, true);
        outcomes.distances = walk(bars, start, side, null, flat, geometry);
        if (engine === 'V2') {
          outcomes.normal = walk(bars, start, side, null, flat, { ...geometry, target: 4 * geometry.stop });
          outcomes.recovery = walk(bars, start, side, null, flat, { ...geometry, target: 5 * geometry.stop });
        } else {
          outcomes.normal = outcomes.recovery = outcomes.distances;
        }
        for (const multiple of multiples) {
          outcomes[`r${multiple}`] = walk(bars, start, side, null, flat, {
            ...geometry, target: Math.round(geometry.stop * multiple * 4) / 4,
          });
        }
      }
      return [{ engine, side, minute, source, outcomes }];
    }) };
  });
}

function execution(trade, plan, scenario) {
  const heldHours = (trade.exit - trade.fill) / (60 * MINUTE);
  const chargedHours = plan.firmId === 'tradeify' ? Math.floor(heldHours) : heldHours;
  const fees = 2 * trade.price * plan.feeBps / 10_000;
  const carry = trade.price * (plan.hourlyBps * chargedHours + scenario.hourlyBps * heldHours) / 10_000;
  const drag = fees + carry + scenario.slip;
  return {
    fill: trade.fill, exit: trade.exit, price: trade.price, drag,
    loss: trade.stopDistance + SLIP + fees + scenario.slip,
    net: trade.gross - drag, adverse: trade.adverse + drag, peakGain: trade.peakGain, marks: trade.marks,
  };
}

function tradeView(days, policy, plan, scenario, cache) {
  const key = JSON.stringify([policy.engine, policy.window, policy.targets, policy.geometry, policy.multiples, plan.feeBps, plan.hourlyBps, plan.firmId === 'tradeify', scenario]);
  if (cache?.has(key)) return cache.get(key);
  const [from, to] = policy.window;
  const view = days.map(({ signals }) => signals.filter(({ engine, minute }) => (
    (policy.engine === 'Both' || engine === policy.engine) && minute >= from && minute < to
  )).flatMap(({ outcomes }) => {
    if (!policy.geometry) return [policy.targets.map((target) => execution(outcomes[target], plan, scenario))];
    if (policy.geometry === 'multiples') {
      const pair = policy.multiples.map((multiple) => outcomes[`r${multiple}`]);
      return pair.every(Boolean) ? [pair.map((trade) => execution(trade, plan, scenario))] : [];
    }
    if (policy.geometry === 'adaptive') {
      if (!outcomes.normal || !outcomes.recovery) return [];
      const normal = execution(outcomes.normal, plan, scenario);
      return [[normal, normal, execution(outcomes.recovery, plan, scenario)]];
    }
    const native = outcomes[policy.geometry];
    if (!native) return [];
    const trade = execution(native, plan, scenario);
    return [[trade, trade]];
  }));
  cache?.set(key, view);
  return view;
}

function phaseTradeView(days, { evaluation, funded }, plan, scenario, cache) {
  const stageView = (stage) => stage && tradeView(days, {
    ...stage,
    targets: stage.targets === undefined ? undefined : [stage.targets, stage.targets],
    multiples: stage.multiples === undefined ? undefined : [stage.multiples, stage.multiples],
  }, plan, scenario, cache);
  return { evaluation: stageView(evaluation), funded: stageView(funded) };
}

function sessionCalendar(days) {
  return days.map(({ date }) => Date.parse(date) / 86_400_000);
}

function rules(plan) {
  return {
    phases: plan.phases ?? [plan.target],
    equityTarget: plan.targetBasis === 'equity',
    dailyLoss: plan.dailyLoss,
    dailyMode: plan.dailyMode,
    dailyOnBalance: plan.firmId === 'propr' || plan.dailyReference === 'balance-pct',
    fundedDailyLoss: plan.fundedDailyLoss ?? plan.dailyLoss,
    staticLoss: plan.staticLoss,
    fundedStaticLoss: plan.fundedStaticLoss ?? plan.fundedFloor ?? plan.staticLoss,
    strictFloor: plan.firmId === 'vest' || plan.strictFloor === true,
    leverage: plan.leverage,
    fundedLeverage: plan.fundedLeverage ?? plan.leverage,
    maxOrder: plan.maxOrderNotional ? plan.maxOrderNotional / plan.capital : Infinity,
    payoutMin: Math.max(plan.payoutGross / plan.capital, plan.payoutMinPct || 0),
    payoutMode: plan.payoutMode,
    payoutWaitDays: Math.max(1, plan.payoutWaitDays || 0),
    payoutEligibilityPct: plan.payoutEligibilityPct ?? 0,
    payoutFraction: plan.payoutFraction ?? 1,
    firstPayoutGross: plan.firstPayoutCash === undefined ? undefined : plan.firstPayoutCash / (plan.capital * plan.split),
    postPayoutBaseline: plan.postPayoutBaseline === true,
    raiseFloorAfterPayout: plan.raiseFloorAfterPayout || plan.postPayoutFloor !== undefined,
    postPayoutFloor: 1 + (plan.postPayoutFloor ?? 0),
    postPayoutFloorStrict: plan.postPayoutFloorStrict === true,
    maxGross: plan.firmId === 'tradeify' ? 80000 / plan.capital : Infinity,
    dailyProfitCap: plan.dailyProfitCap ?? Infinity,
    dailyProfitCapStage: plan.dailyProfitCapStage,
    profitCapAtClose: plan.profitCapAtClose === true,
    evalInactivity: plan.evalInactivity ?? Infinity,
    fundedInactivity: plan.fundedInactivity ?? Infinity,
    consistency: plan.consistency ?? 0,
    fundedConsistency: plan.fundedConsistency ?? 0,
    trailing: plan.trailing,
    fundedTrailing: plan.fundedTrailing ?? plan.trailing,
    carryPhaseBalance: plan.carryPhaseBalance === true,
    resetTrailingOnPayout: plan.resetTrailingOnPayout === true,
    minEvalDays: plan.minEvalDays ?? 0,
    minFundedDays: plan.minFundedDays ?? 0,
    extension: plan.extension && {
      daily: plan.extension.daily / plan.capital,
      max: plan.extension.max / plan.capital,
    },
  };
}

function breached(equity, floor, strict) {
  return strict ? equity < floor - EPSILON : equity <= floor + EPSILON;
}

function withinConsistency(biggestDay, total, share) {
  return !share || (total > 0 && biggestDay <= share * total + EPSILON);
}

function closeTrailingFloor(peak, loss) {
  return Math.min(1, peak - loss);
}

function liveTrade(trade, account) {
  const { balance, units, floor, strict, dailyFloor, dailyMode, loss, trailing, target } = account;
  let peak = account.peak;
  const worst = Math.min(balance - units * trade.adverse, balance + units * trade.net);
  const soft = dailyMode === 'soft' && dailyFloor > floor && breached(worst, dailyFloor, false);
  const possiblePass = balance + (trade.peakGain - trade.drag) * units >= target;
  if (!soft && !possiblePass && trailing !== 'intraday-capped') {
    const failed = breached(worst, floor, strict) || (dailyMode === 'hard' && breached(worst, dailyFloor, false));
    return { failed, peak, balance: balance + units * trade.net };
  }
  for (const [best, adverse, openingLoss] of trade.marks) {
    if (trailing === 'intraday-capped') peak = Math.max(peak, balance + (best - trade.drag) * units);
    const hardFloor = trailing === 'intraday-capped' ? Math.max(floor, closeTrailingFloor(peak, loss)) : floor;
    const equity = balance - (adverse + trade.drag) * units;
    if (soft && dailyFloor > hardFloor && breached(equity, dailyFloor, false)) {
      const openingEquity = balance - (openingLoss + trade.drag) * units;
      return { failed: breached(openingEquity, hardFloor, strict), peak, balance: Math.min(dailyFloor, openingEquity), paused: true };
    }
    if (breached(equity, hardFloor, strict) || (dailyMode === 'hard' && breached(equity, dailyFloor, false))) {
      return { failed: true, peak };
    }
    if (balance + (best - trade.drag) * units >= target) return { failed: false, peak, balance: target };
  }
  return { failed: false, peak, balance: balance + units * trade.net };
}

function replay(view, indices, plan, policy, calendar) {
  const separatePhases = !Array.isArray(view);
  const reserve = plan.payoutMode === 'all' ? 0 : (separatePhases ? policy.funded.reserve : policy.reserve);
  let phase = 0;
  let balance = 1;
  let peak = 1;
  let grossCash = 0;
  let pending = 0;
  let nextPhase = false;
  let claimDay = -1;
  let bestDay = 0;
  let cycleStart = 1;
  let tradingDays = 0;
  let evaluationPassed = !plan.phases.length;
  let evaluationPassedOn = null;
  let paid = false;
  let evalTrades = 0;
  let fundedTrades = 0;
  let firstCash = 0;
  let softPauses = 0;
  let fundedStarted = evaluationPassed;
  let lastActivity = calendar?.[0];
  let status = evaluationPassed ? 'funded open' : 'evaluation open';
  let tradeBreach = false;
  let extraCost = 0;
  let maximumExtension = 0;

  for (let day = 0; day < indices.length; day++) {
    if (nextPhase) {
      phase++;
      nextPhase = false;
      const carry = phase < plan.phases.length && plan.carryPhaseBalance;
      if (!carry) {
        balance = 1;
        peak = 1;
      }
      tradingDays = 0;
      cycleStart = balance;
      bestDay = 0;
      lastActivity = calendar?.[day];
    }
    const funded = phase === plan.phases.length;
    fundedStarted ||= funded;
    status = funded ? 'funded open' : 'evaluation open';
    if (day === claimDay) {
      balance -= pending;
      grossCash += pending;
      if (!paid) firstCash = pending;
      pending = 0;
      paid = true;
      if (plan.resetTrailingOnPayout) peak = 1;
      cycleStart = balance;
      bestDay = 0;
      tradingDays = 0;
      if (plan.firstPayoutGross !== undefined) {
        status = 'first payout settled';
        break;
      }
      if (grossCash >= plan.maxGross) {
        status = 'live transition';
        break;
      }
    }
    if (pending) continue;
    if (calendar && calendar[day] - lastActivity >= (funded ? plan.fundedInactivity : plan.evalInactivity)) {
      status = funded ? 'funded inactivity breach' : 'evaluation inactivity breach';
      break;
    }

    const startBalance = balance;
    const loss = funded ? plan.fundedStaticLoss : plan.staticLoss;
    const dailyLoss = (funded ? plan.fundedDailyLoss : plan.dailyLoss) * (plan.dailyOnBalance ? startBalance : 1);
    let dailyFloor = dailyLoss && plan.dailyMode !== 'none' ? startBalance - dailyLoss : -Infinity;
    const trailing = funded ? plan.fundedTrailing : plan.trailing;
    const raised = paid && plan.raiseFloorAfterPayout;
    const strict = raised ? plan.postPayoutFloorStrict : plan.strictFloor;
    const floor = () => Math.max(1 - loss - (funded ? 0 : maximumExtension),
      trailing ? closeTrailingFloor(peak, loss) : -Infinity, raised ? plan.postPayoutFloor : -Infinity);
    if (breached(balance, floor(), strict)) {
      status = funded ? 'funded breach' : 'evaluation breach';
      break;
    }
    const capApplies = plan.dailyProfitCapStage === 'funded' ? funded : plan.dailyProfitCapStage !== 'evaluation' || !funded;
    const profitCap = capApplies ? plan.dailyProfitCap : Infinity;
    const target = funded ? Infinity : 1 + plan.phases[phase];
    const stage = funded ? 'funded' : 'evaluation';
    const activePolicy = separatePhases ? policy[stage] : policy;
    const activeView = separatePhases ? view[stage] : view;
    const bracket = funded && !separatePhases ? 1 : 0;
    const risk = separatePhases ? activePolicy.risk : activePolicy.risk[bracket];
    const leverage = funded ? plan.fundedLeverage : plan.leverage;
    let free = -Infinity;
    let entries = 0;
    for (const pair of activeView[indices[day]]) {
      if (entries >= activePolicy.entries) break;
      const trade = pair[activePolicy.geometry === 'adaptive' && balance < 1 - EPSILON ? 2 : bracket];
      if (trade.fill < free) continue;
      let currentFloor = floor();
      if (plan.extension && !funded && extraCost === 0) {
        const room = balance - Math.max(currentFloor, dailyFloor);
        const floorGap = Math.abs(dailyFloor - currentFloor);
        // Purchase assumes payment confirmation while flat, before the next entry.
        if (room > EPSILON && room <= .01 + EPSILON && floorGap >= .01 - EPSILON) {
          if (dailyFloor > currentFloor && plan.extension.daily > 0) {
            dailyFloor -= .01;
            extraCost = plan.extension.daily;
          } else if (currentFloor > dailyFloor && plan.extension.max > 0) {
            maximumExtension = .01;
            currentFloor = floor();
            extraCost = plan.extension.max;
          }
        }
      }
      const availableRisk = activePolicy.guard ? (balance - Math.max(currentFloor, dailyFloor)) * activePolicy.guard : risk;
      if (availableRisk < risk * (activePolicy.minRiskFraction ?? .25)) break;
      const notional = Math.min(Math.min(balance, 1) * leverage, plan.maxOrder);
      const units = Math.min(risk / trade.loss, availableRisk / trade.loss, notional / trade.price);
      if (units <= EPSILON) break;
      if (funded) fundedTrades++;
      else evalTrades++;
      lastActivity = calendar?.[day];
      entries++;
      free = trade.exit + MINUTE;
      const equityGoal = plan.equityTarget && tradingDays + 1 >= plan.minEvalDays && !plan.consistency ? target : Infinity;
      const execution = liveTrade(trade, {
        balance, units, floor: currentFloor, strict, peak, loss, dailyFloor, dailyMode: plan.dailyMode,
        trailing, target: equityGoal,
      });
      tradeBreach = execution.failed;
      if (tradeBreach) break;
      peak = execution.peak;
      balance = plan.profitCapAtClose ? execution.balance : Math.min(startBalance + profitCap, execution.balance);
      if (execution.paused) {
        softPauses++;
        break;
      }
      if (trailing === 'closed') peak = Math.max(peak, balance);
      const dayProfit = balance - startBalance;
      if (!plan.profitCapAtClose && dayProfit >= profitCap - EPSILON) break;
      if (activePolicy.dailyPause && dayProfit <= -risk + EPSILON) break;
      if (balance >= target && tradingDays + 1 >= plan.minEvalDays
        && withinConsistency(Math.max(bestDay, dayProfit), balance - cycleStart, plan.consistency)) break;
    }

    if (tradeBreach) {
      status = funded ? 'funded breach' : 'evaluation breach';
      break;
    }
    if (plan.profitCapAtClose) balance = Math.min(startBalance + profitCap, balance);
    if (entries) tradingDays++;
    if (trailing === 'eod') peak = Math.max(peak, balance);
    bestDay = Math.max(bestDay, balance - startBalance);
    if (!funded && balance >= target && tradingDays >= plan.minEvalDays
      && withinConsistency(bestDay, balance - cycleStart, plan.consistency)) {
      nextPhase = true;
      if (phase + 1 === plan.phases.length) {
        status = 'passed, awaiting funding';
        evaluationPassed = true;
        evaluationPassedOn = day;
      } else {
        status = 'phase passed';
      }
    }
    if (!funded || tradingDays < plan.minFundedDays) continue;
    const cycleProfit = balance - cycleStart;
    const available = balance - 1;
    const withdrawable = plan.postPayoutBaseline ? Math.min(available, cycleProfit) : available;
    const minimum = Math.max(plan.payoutMin, plan.firstPayoutGross ?? 0);
    const request = Math.min(withdrawable * plan.payoutFraction, available - reserve);
    if (request > 0 && request + EPSILON >= minimum
      && cycleProfit + EPSILON >= plan.payoutEligibilityPct
      && withinConsistency(bestDay, cycleProfit, plan.fundedConsistency)) {
      pending = request;
      claimDay = day + plan.payoutWaitDays;
    }
  }
  return { grossCash, firstCash, pending, extraCost, evaluationPassed, evaluationPassedOn, fundedStarted, trades: evalTrades + fundedTrades, evalTrades, fundedTrades, softPauses, status };
}

module.exports = { STOP, SLIP, BASE, STRESS, markets, tradeView, phaseTradeView, sessionCalendar, rules, replay, walk, withinConsistency, liveTrade };
