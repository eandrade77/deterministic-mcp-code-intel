export function computeSavingsPct(baselineTokens, returnedTokens) {
  if (baselineTokens <= 0) return 0;
  const saved = Math.max(0, baselineTokens - returnedTokens);
  return Number(((saved / baselineTokens) * 100).toFixed(1));
}
