import "server-only";

import { createHash, timingSafeEqual } from "node:crypto";

const MAX_PASSCODE_INPUT_LENGTH = 256;

function digestPasscode(value: string): Buffer {
  return createHash("sha256").update(value, "utf8").digest();
}

/**
 * Compare a user-submitted passcode against the server-configured passcode in
 * constant time using SHA-256 digests so input length is never leaked.
 * Never logs or echoes either value.
 */
export function verifyDemoPasscode(
  submitted: unknown,
  expected: string,
): boolean {
  if (typeof submitted !== "string") {
    return false;
  }
  if (submitted.length === 0 || submitted.length > MAX_PASSCODE_INPUT_LENGTH) {
    return false;
  }
  const submittedDigest = digestPasscode(submitted);
  const expectedDigest = digestPasscode(expected);
  return timingSafeEqual(submittedDigest, expectedDigest);
}
