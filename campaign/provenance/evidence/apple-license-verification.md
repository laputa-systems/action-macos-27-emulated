# Apple license terms verification (observed 2026-12-26 UTC)

All URLs below returned HTTP 200 via curl during this audit. Only official apple.com / developer.apple.com
documents are cited. No legal conclusion is drawn beyond recording the documented terms; whether a
particular use is permitted requires owner/legal review.

## 1. SOFTWARE LICENSE AGREEMENT FOR macOS

- URL: https://www.apple.com/legal/sla/docs/macOS27.pdf
- Observed: HTTP 200, 6,253,590 bytes, sha256 `c84027cb409c27847a2d19ad4d29887b957d4d3bd1abfebb5f3871238a5f8eeb`
- Document title (text extracted from PDF): "SOFTWARE LICENSE AGREEMENT FOR macOS — For use on Apple-branded Systems"
- Section 2.J "Other Use Restrictions" (text extracted from PDF):
  > "The grants set forth in this License do not permit you to, and you agree not to, install, use or run
  > the Apple Software on any non-Apple-branded computer, or to enable others to do so."

## 2. Xcode and Apple SDKs Agreement

- URL: https://www.apple.com/legal/sla/docs/xcode.pdf
- Observed: HTTP 200, 201,889 bytes, 16 pages, sha256 `5e6bd16bcba3dd591bde1c57f7c6f19f08a194c84cdc54485c4660f90e2a26ec`
- Wording observed via web search snippet of the official URL (untrusted search result; local text extraction
  from this PDF was not possible with the tools on this host because its text is custom-font-encoded):
  > "Apple Software or Apple Services on any non-Apple-branded computer or device, or to enable others to do so."
- Status: URL and file hash verified; exact clause text is recorded as search-snippet evidence, not from
  a verified local text extraction. Re-extract with a PDF text tool before relying on a quotation.

## 3. Apple Developer Program License Agreement (HTML)

- URL: https://developer.apple.com/support/terms/apple-developer-program-license-agreement/
- Observed: HTTP 200, 849,506 bytes, sha256 `04445cbb619f2e4794c792d5a2f53c0fa89059367dec4af40fe91e38a29b7626`
- Text extracted from the HTML page:
  > "You agree not to install, use or run the Apple SDKs on any non-Apple-branded computer, and not to
  > install, use or run iOS, iPadOS, macOS, tvOS, visionOS, watchOS, and Provisioning Profiles on or in
  > connection with devices other than Apple-branded products, or to enable others to do so."

## Application to this campaign

- GitHub-hosted `ubuntu-24.04-arm` / `ubuntu-26.04-arm` runners are non-Apple-branded computers.
- The pinned owngoal action downloads and runs Apple macOS 27.2.1 firmware userland (through iDroid) and
  Xcode 27.3 / Apple SDKs on `ubuntu-24.04-arm` (see evidence/owngoal-findings.md). The documents above
  state these uses are not permitted on non-Apple-branded computers.
- The campaign's distribution/authority gate (ROADMAP.md) requires independently established
  authorization for such use. No authorization document or owner approval was found in the audited
  repositories; status is therefore **blocked / authorization not established**, not "authorized".
- iDroid's own README records the firmware license responsibility as the user's: "downloaded from
  Apple's servers during setup (Apple's software, under Apple's license; complying with that license is
  up to you)" (README.md:123 at pinned commit).
