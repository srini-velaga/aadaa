/**
 * Links between the demo and the private site, from each server's settings. They
 * share nothing else (ADR 0023). Null hides the links, so that a missing or wrong
 * setting never sends anyone to another place.
 */
function address(value: string | undefined, form: RegExp) {
  return value && form.test(value) ? value : null;
}

/** On the demo: the private site's sign-in page. */
export const signInAddress = () =>
  address(process.env.SIGN_IN_URL, /^https:\/\/[a-z0-9.-]+\/sign-in$/);

/** On the private site: the demo, without a slash at the end. */
export const demoAddress = () =>
  address(process.env.DEMO_URL, /^https:\/\/[a-z0-9.-]+$/);
