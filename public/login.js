// Google sign-in through Clerk. Clerk is only needed at the moment of signing in. After that the app remembers the device with
// a cookie of its own, so opening the app on a phone has nothing more to load.
let loading = null;

export function clerk(key) {
  loading ??= new Promise((done, fail) => {
    const script = document.createElement("script");
    script.src = `https://${atob(key.split("_")[2]).slice(0, -1)}/npm/@clerk/clerk-js@6/dist/clerk.browser.js`;
    script.crossOrigin = "anonymous";
    script.dataset.clerkPublishableKey = key;
    script.onload = () => window.Clerk.load().then(() => done(window.Clerk), fail);
    script.onerror = fail;
    document.head.append(script);
  });
  loading.catch(() => { loading = null; });
  return loading;
}

export async function toGoogle(key) {
  const c = await clerk(key);
  if (c.session) return c.session;
  const back = `${location.origin}/sso-callback`;
  await c.client.signIn.authenticateWithRedirect({
    strategy: "oauth_google", oidcPrompt: "select_account", redirectUrl: back, redirectUrlComplete: back,
  });
  return new Promise(() => {}); // the page is on its way to Google
}

// Clerk has handleRedirectCallback for this, but that leaves the page before the app can trade the session for its own cookie.
export async function fromGoogle(key) {
  const c = await clerk(key);
  if (c.session) return c.session;
  const { signIn, signUp } = c.client;
  const id = signIn.firstFactorVerification.status === "transferable" // the first visit: Clerk does not have this account yet
    ? (await signUp.create({ transfer: true })).createdSessionId : signIn.createdSessionId;
  if (id) await c.setActive({ session: id });
  return c.session;
}
