const encode = (bytes: ArrayBuffer) =>
  btoa(String.fromCharCode(...new Uint8Array(bytes)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");

function decode(text: string) {
  const plain = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(plain, (letter) => letter.charCodeAt(0));
}

type Descriptors = readonly { id: string }[] | undefined;
const known = (list: Descriptors) =>
  list?.map(({ id }) => ({ type: "public-key" as const, id: decode(id) }));

/** Whether this browser can use passkeys at all. */
export const supportsPasskeys = () =>
  typeof window !== "undefined" && "PublicKeyCredential" in window;

/**
 * Asks the device to make a passkey. Older browsers can't turn the answer into JSON by
 * themselves. We insist on the look, the fingerprint or the PIN, which Supabase doesn't.
 */
export async function makePasskey(
  options: Omit<PublicKeyCredentialCreationOptionsJSON, "extensions">,
) {
  const made = (await navigator.credentials.create({
    publicKey: {
      ...options,
      challenge: decode(options.challenge),
      user: { ...options.user, id: decode(options.user.id) },
      excludeCredentials: known(options.excludeCredentials),
      authenticatorSelection: {
        residentKey: "required",
        requireResidentKey: true,
        userVerification: "required",
      },
    } as PublicKeyCredentialCreationOptions,
  })) as PublicKeyCredential;
  const response = made.response as AuthenticatorAttestationResponse;
  return {
    id: made.id,
    rawId: made.id,
    type: "public-key" as const,
    clientExtensionResults: {},
    response: {
      clientDataJSON: encode(response.clientDataJSON),
      attestationObject: encode(response.attestationObject),
      transports: response.getTransports?.() ?? [],
    },
  };
}

/** Asks for one of the person's passkeys. The device shows which ones it has. */
export async function askForPasskey(
  options: Omit<PublicKeyCredentialRequestOptionsJSON, "extensions">,
  signal: AbortSignal,
) {
  const found = (await navigator.credentials.get({
    signal,
    publicKey: {
      ...options,
      challenge: decode(options.challenge),
      allowCredentials: known(options.allowCredentials),
      userVerification: "required",
    } as PublicKeyCredentialRequestOptions,
  })) as PublicKeyCredential;
  const response = found.response as AuthenticatorAssertionResponse;
  const { userHandle } = response;
  return {
    id: found.id,
    rawId: found.id,
    type: "public-key" as const,
    clientExtensionResults: {},
    response: {
      clientDataJSON: encode(response.clientDataJSON),
      authenticatorData: encode(response.authenticatorData),
      signature: encode(response.signature),
      ...(userHandle && { userHandle: encode(userHandle) }),
    },
  };
}
