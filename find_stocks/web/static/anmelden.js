"use strict";
// Anmelde-Seite (Phase D): Anmelde-Link anfordern oder Passkey benutzen. Keine Inline-Skripte (CSP).
const $ = (id) => document.getElementById(id);
const say = (t) => { $("status").textContent = t; };

async function post(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
                                body: JSON.stringify(body || {}), credentials: "same-origin" });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

const b64ToBuf = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(s.length / 4) * 4, "=")), (c) => c.charCodeAt(0)).buffer;
const bufToB64 = (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

$("link-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    const j = await post("/auth/link", { email: $("email").value });
    say(j.hinweis + " Der Link gilt 15 Minuten.");
  } catch (e) { say(e.message); }
});

$("passkey").addEventListener("click", async () => {
  if (!window.PublicKeyCredential) { say("Dieser Browser kann keine Passkeys. Bitte den Anmelde-Link nutzen."); return; }
  try {
    const { flow, options } = await post("/auth/passkey/login/options");
    options.challenge = b64ToBuf(options.challenge);
    (options.allowCredentials || []).forEach((c) => { c.id = b64ToBuf(c.id); });
    const cred = await navigator.credentials.get({ publicKey: options });
    const r = cred.response;
    await post("/auth/passkey/login/verify", { flow, credential: {
      id: cred.id, rawId: bufToB64(cred.rawId), type: cred.type,
      response: { clientDataJSON: bufToB64(r.clientDataJSON), authenticatorData: bufToB64(r.authenticatorData),
                  signature: bufToB64(r.signature), userHandle: r.userHandle ? bufToB64(r.userHandle) : null } } });
    location.href = "/";
  } catch (e) { say(e.name === "NotAllowedError" ? "Abgebrochen." : e.message); }
});
