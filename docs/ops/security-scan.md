# Current-tree credential scan

## Method and result

The integration tree was scanned with the official Gitleaks **8.30.1** binary:

```text
gitleaks dir --redact --no-banner --report-format json --report-path <private-scratch-report> .
```

The downloaded Linux archive matched its official SHA-256:
`551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb`.
The final scan, including the source-redaction replay safeguard, read approximately
211.41 MB and returned the same **13 raw findings**. Its exit
code was 1 because it reports candidate findings; it was not a zero-finding run.
An independent source-context review found **no live credential in those 13
findings**. No broad ignore, scanner-rule suppression, or test weakening was
introduced. Credential-like literal values are deliberately absent from this
record and were redacted in the scanner report.

## Dispositions

| Source | Finding and disposition |
| --- | --- |
| `tools/suite/tests/smoke_astrbot_runtime.py` | Test password is created from a fixture prefix plus fresh random bytes. No checked-in usable password. |
| `tools/suite/tests/smoke_cooperative_runtime.py` | Same isolated random-password fixture pattern. |
| `vendor/astrbot/dashboard/src/components/config/AstrBotCoreConfigWrapper.vue` | Literal public QQ group invitation URL. Its invitation signature is intended to be shareable; it is not an API credential or a Vue expression. |
| `vendor/astrbot/docs/en/faq.md` | Fenced WebUI startup example labeled first-login password, accompanied by instructions to change it. Documentation example, not a private account password or hash. |
| `vendor/astrbot/docs/zh/faq.md` | Chinese version of the same first-login documentation example. |
| `vendor/astrbot/tests/test_computer_config.py` | Synthetic input to `test_masks_token_values`, which verifies log redaction. |
| `vendor/astrbot/tests/unit/test_diagnostic_redaction.py` — first match | Deliberately invalid synthetic PEM fixture; its body is not valid Base64 key material. |
| `vendor/astrbot/tests/unit/test_diagnostic_redaction.py` — second match | Separate deliberately invalid synthetic PEM redaction fixture. |
| `vendor/astrbot/tests/unit/test_config.py` | Temporary configuration fixture for legacy-password migration, checked against the test/default dashboard password constant. |
| `vendor/llbot-ntqq/src/qqProtocol/direct-lib/mobile/whitelists.ts` | Protocol method names in a signing-command whitelist; the rule spans adjacent string entries. |
| `vendor/llbot-ntqq/src/qqProtocol/direct-lib/cmd.ts` | Protocol command names in the legacy signing superset, not authentication values. |
| `vendor/maibot/dashboard/src/routes/resource/knowledge-base/tabs/TuningTab.tsx` | Result-metric identifier and translation-key metadata. |
| `vendor/maibot/pet-clients/desktop/src-tauri/src/main.rs` | Fixed nonce inside the Windows-only `token_delivery_is_guarded_by_the_exact_document_and_auth_page` test, under `cfg(test)`. |

The current tree also includes explicit regressions requiring bundled MaiBot
provider credentials to be empty and AstrBot recorded webhook tokens to use
synthetic fixture values. These checks prevent distributing recorded usable
credentials as component defaults.

## Scope

This is evidence about the reviewed current source tree. It is not a claim that
all historical commits, the user's private installation, or every third-party
account has been scanned. No user credential was requested, printed, committed,
rotated, or revoked as part of this review.
