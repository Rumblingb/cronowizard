# CronoWizard — MCP Server

**Cron expression builder, validator, humanizer, and next-run calculator.** Let AI agents create, validate, explain, and forecast cron schedules without memorizing syntax.

[![Smithery](https://smithery.ai/badge/@Rumblingb/cronowizard)](https://smithery.ai/server/@Rumblingb/cronowizard)
[![GitHub Pages](https://img.shields.io/badge/landing--page-live-brightgreen)](https://rumblingb.github.io/cronowizard)

## Tools

| Tool | Description | Input |
|------|-------------|-------|
| `cron_validate` | Validate a cron expression and return detailed field analysis | `expression` (required) |
| `cron_next_runs` | Calculate next N run times for a cron expression | `expression`, `count` (1-100), `after` (ISO datetime) |
| `cron_humanize` | Convert a cron expression to plain English | `expression` (required) |
| `cron_builder` | Build a cron expression from natural language | `frequency`, `at_time`, `day_of_week`, `day_of_month`, `interval_minutes`, or full custom fields |
| `cron_list_formats` | List common cron patterns with descriptions | `search` (optional filter) |

## Pricing

| Tier | Calls | Cost |
|------|-------|------|
| Free | 50 calls/month | $0 |
| Pro | Unlimited | ~~$12~~ **$7/mo** (launch price) |

Get your Pro key → [Buy Now](https://buy.stripe.com/your-link-here)

## Installation

### Via Smithery (Recommended)

```bash
npx @smithery/cli install @Rumblingb/cronowizard --client claude-mcp
```

### Manual

```bash
git clone https://github.com/Rumblingb/cronowizard.git
cd cronowizard
pip install -r requirements.txt
```

### Claude Desktop Config

Add to your Claude Desktop MCP config (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "cronowizard": {
      "command": "python",
      "args": ["-m", "server"],
      "env": {
        "PRO_KEY": "your-pro-key-here"
      }
    }
  }
}
```

## Usage Examples

### Validate a cron expression

```json
{
  "expression": "*/15 9-17 * * 1-5"
}
```
→ *Valid: Runs every 15 minutes, 9 AM-5 PM, Monday-Friday*

### Calculate next runs

```json
{
  "expression": "0 9 * * 1",
  "count": 3
}
```
→ *Next 3 Mondays at 9:00 AM*

### Humanize

```json
{
  "expression": "0 0 1 */3 *"
}
```
→ *Runs at midnight on day 1, every 3 months*

### Builder — natural language

```json
{
  "frequency": "weekly",
  "at_time": "09:30",
  "day_of_week": "mon"
}
```
→ *Generates: `30 9 * * 1`*

## Architecture

```
┌─────────────┐     stdio      ┌──────────────────────┐
│  MCP Client  │ ◄───────────► │   cronowizard MCP    │
│  (Claude,    │    JSON-RPC   │   server.py          │
│   IDE, etc)  │     2.0       │                      │
└─────────────┘                │  ┌────────────────┐  │
                               │  │  Cron Engine   │  │
                               │  │  ────────────  │  │
                               │  │  • Parse/Expand│  │
                               │  │  • Validate    │  │
                               │  │  • Next-Run    │  │
                               │  │  • Humanize    │  │
                               │  │  • Builder     │  │
                               │  └────────────────┘  │
                               │                      │
                               │  Rate Limiter: 50/mo │
                               │  Pro: Unlimited      │
                               └──────────────────────┘
```

## Error Handling

All errors are returned as structured JSON in the response content — never as exceptions. Example error:
```json
{
  "error": "Invalid cron expression. Must be 5 fields: minute hour day-of-month month day-of-week"
}
```

## Supported Formats

- **Standard**: 5-field cron (`minute hour dom month dow`)
- **Special**: `@yearly`, `@monthly`, `@weekly`, `@daily`, `@hourly`, `@reboot`
- **Operators**: `*` (all), `*/N` (every N), `N-M` (range), `N,M` (list)

## License

MIT — AgentPay Labs
