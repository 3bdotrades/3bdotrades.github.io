const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { catalog, customOffers, priceOffers } = require('./perps_optimize.cjs');

const base = require('../data/perps-plans.json');
const e8Prices = require('../data/perps-e8-custom-prices.json');
const variants = [
  ...require('../data/perps-variants-tradeify-e8.json'),
  ...require('../data/perps-variants-mfp-propr.json'),
  ...require('../data/perps-variants-vest.json'),
];

const fields = [
  'id', 'plan', 'capital', 'fee', 'listFee', 'firstOrder', 'bundle',
  'target', 'phases', 'carryPhaseBalance',
  'dailyLoss', 'dailyMode', 'staticLoss', 'standardStaticLoss',
  'trailing', 'fundedTrailing', 'fundedStaticLoss', 'fundedFloor', 'fundedDailyLoss',
  'consistency', 'fundedConsistency',
  'payoutMode', 'payoutGross', 'payoutMinPct', 'payoutMaxGross', 'payoutMaxPct', 'payoutFraction', 'payoutEligibilityPct', 'split',
  'dailyProfitCap', 'dailyProfitCapStage', 'minEvalDays', 'minFundedDays', 'payoutWaitDays',
  'postPayoutFloorStrict', 'postPayoutFloor',
];

const ruleSources = {
  tradeify: 'https://help.tradeifyperps.co/en/articles/18320034-the-limitless-plan-guide',
  'mfp-elite': 'https://docs.myfundedperpetuals.com/guides/elite-accounts',
  'mfp-select': 'https://myfundedperpetuals.com/faq',
  'mfp-direct': 'https://docs.myfundedperpetuals.com/guides/direct-accounts',
  'e8-classic': 'https://help.e8markets.com/en/articles/18310577-e8-classic-v-2',
  'e8-one': 'https://help.e8markets.com/en/articles/11775980-e8-one',
  'e8-pro': 'https://e8markets.com/e8-pro',
  propr: 'https://www.propr.xyz/rules',
  vest: 'https://docs.vestmarkets.com/vest-capital/account-tiers',
};

function publicProgram(plan) {
  const family = plan.id.split('-').slice(0, 2).join('-');
  const rules = Object.fromEntries(fields.filter(key => plan[key] !== undefined).map(key => [key, plan[key]]));
  if (plan.raiseFloorAfterPayout) rules.postPayoutFloor ??= 0;
  const promotion = plan.promotion && {
    code: plan.promotion.code,
    firstTwoFee: plan.promotion.firstTwoFee,
    source: plan.promotion.source,
  };
  return { ...rules, promotion, url: ruleSources[family] ?? ruleSources[plan.firmId] };
}

function buildPrograms(asOf) {
  const { included, disabled } = catalog(base, customOffers(variants, e8Prices));
  const priced = priceOffers(included);
  const programs = priced.filter(plan => !plan.quoteOnly && !plan.extension);
  const unavailable = included.filter(plan => plan.quoteOnly).map(({ firmId, plan }) => ({
    firmId, plan, exclusion: 'The public configurator has no verified price for this setup.',
  }));
  return {
    asOf,
    extensionVariants: priced.filter(plan => plan.extension).length,
    firms: base.map(({ id, firm: name }) => ({
      id,
      name,
      programs: programs.filter(({ firmId }) => firmId === id).map(publicProgram),
    })),
    excluded: [...disabled, ...unavailable].map(({ firmId, plan, exclusion }) => ({ firmId, plan, exclusion })),
  };
}

if (require.main === module) {
  const [asOf] = process.argv.slice(2);
  assert.match(asOf ?? '', /^\d{4}-\d{2}-\d{2}$/, 'Usage: node tools/build_perps_programs.cjs YYYY-MM-DD');
  const output = path.join(__dirname, '../data/perps-programs.json');
  fs.writeFileSync(output, JSON.stringify(buildPrograms(asOf)) + '\n');
}

module.exports = { buildPrograms };
