# The print reads the manifest on the VDR

Decided by Thas on 2026-11-30.

When a Wallet prints a credential, `ait-mimoto` reads `<credential configuration id>/v1/manifest.json` under the VDR's `/templates/` and follows it: the manifest names the one template and the one Background, or says there is none. Upstream Mimoto instead reads a template under a fixed name at the top of that folder, prints a generic fallback when that file is missing, and takes the Background from Certify's metadata. `ait-mimoto` reads none of the three. The change is the third to upstream's class (`src/mimoto/README.md`).

The manifest is the same file VC Lab writes into a Package (ADR 0003), so what VC Lab exports is what prints, there is one copy of each file on the VDR, and placing a version folder is a plain copy to any static file server. The credential file's `display[0].background_image` is left to the wallet, as the picture on the credential's card, so an organisation can have one without the other.

What may surprise:

- A credential configuration without a version folder fails to print; nothing generic stands in. A failed print is better than a page nobody designed.
- Mimoto checks nothing in the manifest. VC Lab checks it at Export and Load Package; a file edited by hand after that is checked by nobody. A Background that can't be fetched prints without it.
- The version folder has to be on the VDR before an `ait-mimoto` image with this change runs.
- The issuer id isn't in the path, so two issuers sharing one VDR folder and a credential configuration id would collide. One folder serves one Installation.
- The version is the hard-coded `v1`, until it comes with the access token.

It is hard to reverse: the layout is what organisations place on their own VDRs.

Considered: keeping the fixed name and copying the template to it (rejected: the template is there twice, and updating only one copy prints the old one with no error); a symlink from the fixed name to the version folder (rejected: not every static file server has symlinks, and the Background would still come from Certify); an nginx rule that rewrites the fixed name (rejected: it ties the VDR to nginx and leaves the manifest deciding nothing).
