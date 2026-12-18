/**
 * Uncertainty-tied k-effective display formatter (M3-T09, Section 2.5).
 *
 * k-eff is stored internally as full float64 (JS number) and displayed to at most
 * three decimal places -- never showing more digits than the 1-sigma uncertainty
 * supports -- followed by 1 sigma and 6 sigma in pcm.
 */

export const SIX_SIGMA_KEFF_LIMIT = 0.0005;
export const ONE_SIGMA_KEFF_THRESHOLD = SIX_SIGMA_KEFF_LIMIT / 6.0;
const PCM_PER_DK = 100000.0;

export function supportedKeffDecimalPlaces(stdDev: number): number {
  const sigma = Math.abs(stdDev);
  if (!Number.isFinite(sigma) || sigma >= 0.5) {
    return 0;
  }
  if (sigma >= 0.05) {
    return 1;
  }
  if (sigma >= 0.005) {
    return 2;
  }
  return 3;
}

export function formatKeffDisplay(keffMean: number, keffStdDev: number): string {
  const sigma = Math.abs(keffStdDev);
  const decimals = supportedKeffDecimalPlaces(sigma);
  const oneSigmaPcm = sigma * PCM_PER_DK;
  const sixSigmaPcm = 6.0 * oneSigmaPcm;
  return `${keffMean.toFixed(decimals)} (1 sigma = ${oneSigmaPcm.toFixed(1)} pcm, 6 sigma = ${sixSigmaPcm.toFixed(1)} pcm)`;
}
