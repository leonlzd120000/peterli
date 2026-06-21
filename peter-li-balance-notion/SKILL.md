---
name: peter-li-balance-notion
description: Track Peter Li balance changes in a Notion database. Use when the user gives a deduction, recharge, warehouse fee, pallet/truck fee, handling fee, rent, supplies, or any Peter Li balance update and expects the latest balance plus a Notion ledger row. Also use when creating, repairing, or extending the Peter Li Notion balance table/schema.
---

# Peter Li Balance Notion

## Purpose

Maintain a running Peter Li balance and append each balance change to the Notion database `Peter Li`.

Use the bundled script for routine entries:

```bash
python3 scripts/record_peter_li_balance.py \
  --date YYYY-MM-DD \
  --before 2475.56 \
  --amount -400 \
  --remark "今天提4拖，400"
```

Use positive `--amount` for recharge and negative `--amount` for deductions. The script calculates `变更后余额` and creates one Notion row.

## Notion Requirements

Before using this skill on a new computer:

1. Enable or install the Notion MCP server.
2. Run `codex mcp login notion`.
3. Set the target Notion data source ID in one of these ways:
   - Environment variable: `PETER_LI_NOTION_DATA_SOURCE_ID`
   - Script flag: `--data-source-id`
   - Skill default inside `scripts/record_peter_li_balance.py`

For the existing table created in this conversation, the data source ID is:

```text
beeecc3f-108a-4bd1-be6f-e492252734d8
```

The database URL is:

```text
https://www.notion.so/69d258037bf047ba88d9fb45fa0ab643
```

## Ledger Schema

The Notion database should have these properties:

- `日期`: date
- `变更前余额`: number
- `费用金额`: number; negative for deductions, positive for recharge
- `变更后余额`: number
- `备注`: title

Do not use a separate `变动金额` column. It was intentionally removed.

## Workflow

1. Determine the current balance from the latest conversation context or latest Notion row.
2. Parse the user's amount.
   - Fees, costs, rent, handling, supplies, transport, pallets, trucks, and warehouse moves are deductions.
   - Recharge, top-up, deposit, or `充值` are positive amounts.
3. Use the current update date from the environment context for `日期`, unless the user gives a specific date.
4. Create a row with:
   - `变更前余额`: previous balance
   - `费用金额`: signed amount
   - `变更后余额`: previous balance plus signed amount
   - `备注`: the original user wording, cleaned only if necessary
5. Reply with the action and latest balance.

## Common Examples

Deduction:

```bash
python3 scripts/record_peter_li_balance.py \
  --date 2026-06-04 \
  --before 2875.56 \
  --amount -400 \
  --remark "@DASTAN 今天提4拖，400"
```

Recharge:

```bash
python3 scripts/record_peter_li_balance.py \
  --date 2026-05-29 \
  --before 865.56 \
  --amount 5000 \
  --remark "充值5000"
```

If Notion write fails because auth is expired, run `codex mcp login notion` and retry.
