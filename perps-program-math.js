'use strict';

(() => {
  const CENT = .01;
  const EPSILON = 1e-9;

  function quote(plan, pricing) {
    if (pricing === 'list') return { fee: plan.listFee ?? plan.fee, code: null };
    const code = plan.promotion?.code ?? null;
    const offers = [{ fee: plan.fee, code }];
    if (pricing === 'eligible') {
      if (plan.firstOrder) offers.push(plan.firstOrder);
      if (Number.isFinite(plan.promotion?.firstTwoFee)) offers.push({ fee: plan.promotion.firstTwoFee, code });
    }
    const best = offers.reduce((a, b) => b.fee < a.fee ? b : a);
    return { fee: best.fee, code: best.code };
  }

  function hitProbability(loss, target, trailing, fixedLoss) {
    if (target <= 0) return 1;
    if (fixedLoss <= 0) return 0;
    if (!trailing) return fixedLoss / (fixedLoss + target);
    // A tighter fixed floor binds until the trailing floor reaches it. The trail
    // then follows the high-water mark until it locks at starting balance.
    const crossover = loss - fixedLoss;
    const reachTrail = fixedLoss / (fixedLoss + Math.min(target, crossover));
    if (target <= crossover) return reachTrail;
    return reachTrail * Math.exp(-(Math.min(target, loss) - crossover) / loss) * Math.min(1, loss / target);
  }

  function tradingDays(profit, minimum, consistency, dailyCap) {
    if (profit <= 0) return 0;
    return Math.max(1, minimum ?? 0, consistency ? Math.ceil(1 / consistency - EPSILON) : 0,
      dailyCap ? Math.ceil(profit / dailyCap - EPSILON) : 0);
  }

  function accountEV(plan, cashGoal, pricing = 'eligible', limits = 'overall') {
    if (!Number.isFinite(cashGoal) || cashGoal <= 0) throw new RangeError('Cash goal must be positive');
    const { fee, code } = quote(plan, pricing);
    const capital = plan.capital;
    const split = plan.split;
    const fraction = plan.payoutFraction ?? 1;
    const requestedGross = cashGoal / split;
    const minimumGross = Math.max(plan.payoutGross ?? 0, (plan.payoutMinPct ?? 0) * capital);
    const maximumGross = Math.min(plan.payoutMaxGross ?? Infinity, (plan.payoutMaxPct ?? Infinity) * capital);
    const eligibilityProfit = (plan.payoutEligibilityPct ?? 0) * capital;
    const fullRequest = plan.payoutMode === 'all' || fraction < 1;
    const minimumCash = Math.max(minimumGross, fullRequest ? eligibilityProfit * fraction : 0) * split;
    const maximumCash = Number.isFinite(maximumGross) ? maximumGross * split : null;
    const supported = cashGoal >= minimumCash - CENT - EPSILON
      && (maximumCash === null || cashGoal <= maximumCash + EPSILON);
    const retained = Math.max(0, plan.postPayoutFloor ?? 0) * capital;
    const requiredProfit = Math.max(eligibilityProfit, requestedGross / fraction, minimumGross / fraction, requestedGross + retained);
    const evalLoss = (pricing === 'list' ? plan.standardStaticLoss ?? plan.staticLoss : plan.staticLoss) * capital;
    const fundedLoss = (plan.fundedStaticLoss ?? plan.fundedFloor ?? evalLoss / capital) * capital;
    const evalDaily = (plan.dailyLoss ?? 0) * capital;
    const fundedDaily = (plan.fundedDailyLoss ?? plan.dailyLoss ?? 0) * capital;
    const hardDaily = plan.dailyMode === 'hard' ? evalDaily : 0;
    const fundedHardDaily = plan.dailyMode === 'hard' ? fundedDaily : 0;
    const evalLossRoom = limits === 'daily' && hardDaily > 0 ? Math.min(hardDaily, evalLoss) : evalLoss;
    const fundedLossRoom = limits === 'daily' && fundedHardDaily > 0 ? Math.min(fundedHardDaily, fundedLoss) : fundedLoss;
    const dailyCap = plan.dailyProfitCap ? plan.dailyProfitCap * capital : null;
    const evalCap = plan.dailyProfitCapStage === 'funded' ? null : dailyCap;
    const fundedCap = plan.dailyProfitCapStage === 'evaluation' ? null : dailyCap;
    const phases = plan.phases ?? [plan.target];
    const evalTargets = plan.carryPhaseBalance ? phases.slice(-1) : phases;
    const passProbability = evalTargets.reduce((probability, target) =>
      probability * hitProbability(evalLoss, target * capital, plan.trailing, evalLossRoom), 1);
    const fundedProbability = supported
      ? hitProbability(fundedLoss, requiredProfit, plan.fundedTrailing ?? plan.trailing, fundedLossRoom) : null;
    const paidProbability = supported ? passProbability * fundedProbability : null;
    const evalDays = phases.reduce((days, target, index) => {
      const prior = plan.carryPhaseBalance && index ? phases[index - 1] : 0;
      return days + tradingDays((target - prior) * capital, plan.minEvalDays, plan.consistency, evalCap);
    }, 0);
    return {
      fee, code, cash: cashGoal, requiredProfit, passProbability, fundedProbability, paidProbability,
      breakEven: supported ? fee / cashGoal : null, ev: supported ? paidProbability * cashGoal - fee : null,
      minimumCash, maximumCash, hardDaily, fundedHardDaily, evalDaily, fundedDaily, evalLossRoom, fundedLossRoom,
      evalDays, fundedDays: supported ? tradingDays(requiredProfit, plan.minFundedDays, plan.fundedConsistency, fundedCap) : null,
      approvalDays: plan.payoutWaitDays ?? null,
    };
  }

  const api = { accountEV };
  if (typeof module === 'object' && module.exports) module.exports = api;
  else globalThis.PerpsProgramMath = api;
})();
