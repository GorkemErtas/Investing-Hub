# PR #12 dependency security and Windows tooling follow-up

5 December 2026; `feature/serverless-aws`. This follow-up remediates dependencies and reviews local tooling only. The completed architecture/account investigation was not repeated. No account plan, quota, IAM, cloud resources, DNS or EC2 state was changed; nothing was deployed or merged.

## Compatible dependency remediation

| Dependency | Previous lock | Patched lock | Compatibility decision |
| --- | --- | --- | --- |
| fast-xml-parser | 5.12.0 | 5.12.1 | Existing Google Cloud Storage/Firebase dependency range; no parent replacement |
| mongoose | 8.24.7 | 8.24.12 | Retain Mongoose 8 and its existing MongoDB driver; raise the manifest floor to `^8.24.12` |
| websocket-driver | 0.7.5 | 0.8.3 | Existing faye-websocket 0.11.4 accepts `>=0.5.1`; update root and mobile locks without a Firebase upgrade or override |

The XML builder/naming and WebSocket extension dependencies changed within their required ranges. Root cross-spawn and minimatch development dependencies also receive compatible patches. No force upgrade, application API rewrite, Firebase major upgrade or mobile framework migration was used. Regression tests exercise Mongoose filter sanitization and real loopback RFC 6455 text/binary exchange through the unchanged Firebase WebSocket parent.

Root **`npm audit --omit=dev` and full `npm audit` both exit 0, with zero known findings**. This supersedes the three affected-package finding in the preceding review. Sources: [XML validator fix](https://github.com/advisories/GHSA-7cfw-w2rf-f3jc), [Mongoose filter fix](https://github.com/advisories/GHSA-25v4-hrwm-qj9f), [Mongoose projection fix](https://github.com/advisories/GHSA-xfcm-rmv3-crmq), [WebSocket security releases](https://github.com/faye/websocket-driver-node/blob/main/CHANGELOG.md).

The separate mobile production-lock audit improves from **44 to 41 affected packages**, removing both critical findings. It still reports **four high, 36 moderate and one low**. Compatible cross-spawn/ws and related in-range resolutions were refreshed. Remaining findings include Expo/React Native tooling, query-string/decode-uri-component, image-size and tar; fixes require changes beyond the existing supported ranges, including Expo 58/React Native 0.88, query-string 10, image-size 2 or tar 8. These were not forced into the Expo 53 application. The mobile tree is **not certified clean**; its remediation remains a separate compatibility release gate. It is not part of the Lambda/static-website deployment artifact. Native device behavior was not certified by browser tests.

## Python and image security

The exact numerical/model pins remain unchanged: numpy, pandas, scikit-learn, joblib, scipy and the selected Torch build. No model was trained, reselected, promoted or reserialized. The cloud requirements add compatible `urllib3==2.8.0` and `msgpack==1.2.3` fixes. Build tooling is isolated in `ml/requirements-build.txt`: pip 26.3 and setuptools 84.1.0. These also replace vulnerable local installer versions without updating numerical libraries.

pip-audit 2.10.1 runs in an ignored tooling venv. Both cloud/research direct-pin audits exit 0. The installed local dependency-tree audit also exits 0: **49 supported distributions have no known findings; the custom `torch==2.14.1+cpu` distribution is skipped by PyPI metadata lookup**. A separate audit of its corresponding public version `torch==2.14.1` exits 0. This does not independently attest the custom binary. CI audits each resolved cloud/research tree separately, preserving their different dateutil requirements, and saves reports.

Trivy 0.77.0 was obtained from its official release and verified against its published SHA-256. Scans include OS packages and transitive language packages, including vendored installer libraries. Root npm/pip-audit results alone did not expose all bundled installer copies.

| Local image scan | Before | After |
| --- | --- | --- |
| Optional Lambda | 49 OS + eight Python findings; 30 high/critical package findings | **Zero known vulnerabilities**, including the runtime-interface emulator |
| EC2-compatible API | 247 OS + 24 Node findings; 42 high/critical package findings | **Zero Node findings; 236 OS findings, including 17 high without published fixes; zero fixable high/critical** |
| Railway-compatible runtime | Not baselined | **Zero Node/Python findings; 286 OS findings, including 24 high without published fixes; zero fixable high/critical** |

Counts are scanner findings per installed package, not unique CVE counts. Lambda applies vendor AL2023 updates. Debian runtime stages apply vendor package updates. npm/Yarn and pip/setuptools are removed from final runtime images after dependency installation and checks; their unused vendored copies caused additional findings. Build stages retain installer tools. Runtime commands, users, ports, persistent-volume behavior and numerical dependencies are preserved. Network-disabled Lambda import smoke passes. The full Railway runtime is also built/scanned by CI with its existing persistence/privilege smoke test.

Unfixed Debian findings remain visible and require vendor-advisory review before a production release. No claim is made that every repository image is vulnerability-free. CI retains full JSON reports, including unfixed/lower-severity findings, and rejects **fixable high/critical** image findings. No advisory suppression file or excluded vulnerable package is introduced. [AL2023 vendor update guidance](https://docs.aws.amazon.com/linux/al2023/ug/managing-repos-os-updates.html), [Trivy action](https://github.com/aquasecurity/trivy-action).

The 17 high API-image findings span seven advisory families. Vendor triage distinguishes scanner severity from exploit prerequisites; none of these records was suppressed:

| Family | Review |
| --- | --- |
| util-linux, CVE-2026-53613 | A local authorized-user mount/path race. The tested API image runs as UID 1000 and has an unconfigured fstab, without the prerequisite user-mount entries. This is scoped to the tested configuration. [Debian record](https://security-tracker.debian.org/tracker/CVE-2026-53613) |
| systemd, CVE-2026-16742 | Requires a logged-in homed-managed user; the tested image has no systemd-homed executable. Debian postpones its Bookworm fix as a minor issue. [Debian record](https://security-tracker.debian.org/tracker/CVE-2026-16742) |
| zlib, CVE-2023-45853 | Debian ignores this source-package finding for Bookworm because the affected contrib/minizip component is not built. Keep the scanner record rather than claiming an unverified code patch. [Debian record](https://security-tracker.debian.org/tracker/CVE-2023-45853) |
| gzip, CVE-2026-41992 | Crafted files processed by command-line decompression; Bookworm fix postponed. No application reachability clearance is inferred from severity alone. [Debian record](https://security-tracker.debian.org/tracker/CVE-2026-41992) |
| libacl, CVE-2026-54369 | Local symlink/path manipulation through a privileged ACL caller; Bookworm fix postponed and the new API is not individually backportable. [Debian record](https://security-tracker.debian.org/tracker/CVE-2026-54369) |
| ncurses, CVE-2025-69720 | Overflow in the infocmp command-line tool; Debian classifies the Bookworm case as minor/no DSA. [Debian record](https://security-tracker.debian.org/tracker/CVE-2025-69720) |
| Perl, CVE-2026-9538 | Archive::Tar memory exhaustion on malicious archive input; Bookworm fix postponed. [Debian record](https://security-tracker.debian.org/tracker/CVE-2026-9538) |

The Railway image includes additional OS packages; its 24 high findings are retained in the complete report rather than inheriting the API image's narrower component checks. Existing local and CI persistence/privilege smoke passes for that runtime. The Windows host run uses Python UTF-8 mode to read the existing multilingual fixture source. Reassess all image digests and deployment privileges at release time.

Both default Docker contexts now explicitly exclude `.serverless` and `.aws-sam`, keeping private inspection evidence, credentials-adjacent local state and downloaded tooling out of build contexts. The Lambda context remains an explicit source whitelist.

## Windows SAM CLI readiness

The official AWS Windows MSI for **SAM CLI 1.174.1** was downloaded from the versioned AWS GitHub release. SHA-256: `a4053ca2c15ab99780508fc06f8f0f31189d56b694d2cb554b4850755551595d`. Authenticode status is **Valid**, signed by Amazon Web Services, Inc. Windows AMD64, AWS CLI 2.43.2 and long-path support are available.

Registered installation returned MSI exit 1603 / **Error 1925: administrator privileges required**. Current-user mode did not avoid that requirement. The verified MSI's administrative image was successfully extracted to a short path with **exit 0**; the CLI is usable at:

```powershell
$SamCli = 'C:/tmp/ih-sam1741/PFiles64/Amazon/AWSSAMCLI/bin/sam.cmd'
$env:SAM_CLI_TELEMETRY = '0'
$env:AWS_EC2_METADATA_DISABLED = 'true'
& $SamCli --version
& $SamCli validate --lint --region eu-north-1 --template-file deploy/serverless/template.yaml
& $SamCli validate --lint --region us-east-1 --template-file deploy/serverless/frontend.yaml
```

All three commands pass locally. This is a **working local executable from the official MSI, not a registered system installation**. No permanent PATH or security-policy change was made. A normal registered install still needs an administrator; alternatively, explicitly select and retain the verified standalone path for local validation. Earlier extraction attempts in deeper directories hit Windows Installer MAX_PATH errors despite long-path support; the short native Windows path resolves them. [Official Windows installation method](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html).

Only version and local lint validation were performed with SAM. No SAM staging, change set, deployment or account operation was used. Release Node 24 remains verified by Linux CI; the local application checks use supported Node 26.13.0 and Python 3.13.14. Local Docker Desktop was started solely for image builds/scans and disposable loopback tests.

## Validation and remaining prerequisites

Local results: **143 Python tests pass without skips**; **208 Node tests pass**, including isolated Mongo persistence, with only the Windows-inapplicable SIGTERM test skipped. All **32 web browser, seven mobile unit and two mobile browser tests** pass. Type/lint/build, packaged Lambda smoke, isolated frontend build, both-region cfn-lint, SAM lint validation and **176 IAM cases** pass. The Mongo test container and its database were disposable; production databases were not accessed.

Read-only integrity verification again matches **75 selected source files, eight daily model identities, original database/snapshot hashes and pin `f24adc2a679b4146254f4991165a3c05f657515aecf4898c3cd957b8203f8462`**. Original generation timestamps remain `2026-11-01T00:00:00.999Z` and `2026-12-03T06:25:56.651Z`. Saved snapshots, MAE-first selection and production data are unchanged.

Private logs, raw scans, installer files and audit environments remain ignored under `.serverless/security-readiness-2026-12-05/`. Final code-head CI links are recorded in the [readiness review](SERVERLESS_FINAL_READINESS_REVIEW.md#verification). Passing these checks resolves the named root dependency issues and provides usable local SAM validation; it does not clear the previously documented account, permission, concurrency or deployed-runtime prerequisites. Those were not reinvestigated or changed in this task.
