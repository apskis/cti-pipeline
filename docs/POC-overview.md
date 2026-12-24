# CTI Pipeline POC — overview

Sanitized **GeneLabs** build of the CTI automation, reproduced on April's own **AWS and
Azure** with free/open sources. One container image, six components (plus a local console), switchable cloud and
model backend. This file is the context and plan; the **executable source of truth** is the
two deploy runbooks:

- `deploy/aws/deploy-with-claude-code.md`
- `deploy/azure/deploy-with-claude-code.md`

Run either from the repo root with Claude Code. No Docker: AWS builds via **CodeBuild**,
Azure via **`az acr build`**.

## Model backend
- **Cloud** → Bedrock + **Sonnet 4.5** (`us.anthropic.claude-sonnet-4-5-20250929-v1:0`).
  Opus is not available on this Bedrock account (tier gated). Auth: AWS task role; on Azure,
  an AWS IAM user key in Key Vault (cross-cloud, because Claude Code runs the model on
  Bedrock/Vertex, not Azure).
- **Local** → Max plan + **Opus** via `MODEL_BACKEND=subscription` and a
  `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`.

## Free API keys
| Secret | Get it from | Cost | Used by |
|---|---|---|---|
| `NVD_API_KEY` | nvd.nist.gov/developers/request-an-api-key | free | bulletin, reporting, CVE |
| `OTX_API_KEY` | otx.alienvault.com → settings | free | enrichment / feeds |
| `ABUSECH_AUTH_KEY` | auth.abuse.ch | free | enrichment / feeds |
| `SHODAN_API_KEY` | already held | yours | perimeter scan |

Values go into Secrets Manager (AWS) or Key Vault (Azure), entered by April. Never commit.

## Components and cadence
| Component | Cadence | Sources (POC) |
|---|---|---|
| bulletin-scan (Collect) | Mon/Wed/Fri | open feeds, news scraper, NVD |
| perimeter-scan (Watch) | weekly | Shodan |
| reporting (Report) | weekly + quarterly | the above, aggregated (Claude does the analysis) |
| program-console (Measure) | daily, not deployed yet (collector not shipped) | its own KPI data |
| documentation-sync (Govern) | monthly | the repo's doc set |
| threat-hunting (Investigate) | on demand, local only | Splunk (BOTS v3 demo data) |

## Splunk (threat-hunting only)
- Runs locally in Docker with a **Developer License** (10 GB/day). The Free license turns
  token auth off, which breaks the MCP server.
- Filled with **BOTS v3** (github.com/splunk/botsv3), Splunk's public demo data, in the
  `botsv3` index. Its events are from 20 August 2018, so a demo hunt sets
  `HUNT_DATASET=botsv3` and every report says it is demonstration data.
- Claude reaches it through the Splunk MCP Server app. `core/threatpipe/splunk_launcher.py`
  is the bridge. Settings: `SPLUNK_MCP_URL`, `SPLUNK_MCP_TOKEN`, `SPLUNK_MCP_VERIFY_TLS`.
- Steps: `docs/local-setup.md`, "Run a threat hunt".
- A cloud deployment needs a Splunk its containers can reach, with a certificate they trust,
  and the first two settings in Secrets Manager or Key Vault. Not built for this POC.

## Order of operations
1. Get the three free keys (NVD, OTX, abuse.ch); Shodan already held.
2. Run the deploy runbook for the target cloud — it builds the image and stands up every
   component except threat-hunting, smoke-testing bulletin-scan first.
3. Run threat-hunting locally against Splunk with BOTS (see above).
4. Repeat the other cloud from its runbook for the multi-cloud demonstration.

> The earlier `POC_Step1_AWS_Commands.md` (local Docker build/push) is superseded by
> `deploy/aws/deploy-with-claude-code.md` and is intentionally not kept here.
