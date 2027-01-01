# Netie Crew: Never Solve It Twice (Shared Memory with Meko)

Three Netie Crew helpers (**Inbox** for mail, **Operations** for tasks, **Meetings** for meeting notes) share one [Meko](https://mekodata.ai/) datapack. When one helper works out a fix and a person approves it, the fix is saved to Meko. The next time the same issue comes in, through any channel, the other helpers find that fix and reuse it instead of working it out again.

Built for **ContextCon: Remember Everything** (HackerEarth, Meko by YugabyteDB), theme **"Never Solve It Twice"**.

All company data in `data/` is made up. "Selat Parts Trading" and every customer are fictional.

## Architecture

```
  mail ──────► Inbox helper ───────┐
  tasks ─────► Operations helper ──┼──► Meko datapack (one per company)
  meeting ───► Meetings helper ────┘     ├─ memory: approved fixes, FIX[topic], written_by helper
  notes                                  ├─ knowledge: company policy + promoted fixes
                                         ├─ conversations: every turn, reasoning and plan
                                         └─ artifacts: results report
                     ▲
                     └── person approves or rejects each new fix
```

## What is real here and what is not

| Part | Status |
|---|---|
| Meko, local open-source build 1.20261215.0 (Apache 2.0) | **Real Meko.** Used for the results in `results/results_local-meko.*`. No account needed. |
| Meko Cloud (`https://mcp.mekodata.ai/mcp`) | Supported via `--backend meko-cloud` with `MEKO_API_KEY`. Ready to run once an API key is provided. |
| LOCAL STAND-IN (`--backend standin`) | **Not Meko.** A small in-process imitation for offline tests and quick local demos only. |
| The helpers' reasoning | Plain Python rules, not a language model, so runs are repeatable and cost nothing. |
| Netie Crew itself | Netie Crew existed before this hackathon with its own file-based memory. This repository contains only the new shared-Meko prototype built for ContextCon. |

## How it uses Meko

The helpers talk to Meko through its MCP endpoint over Streamable HTTP (Python standard library only, zero external dependencies):

| Meko tool | Used for |
|---|---|
| `datapack_list`, `datapack_create` | One datapack per run, shared by all three helpers |
| `conversation_create` | One stored conversation per helper |
| `knowledgebase_upload_file` | The sample company policy goes into the knowledge base |
| `context_search` | Search before solving: memory, knowledge and past conversations in one call |
| `memory_search` | Confirms the memory results |
| `memory_get_all` | Fallback listing when search misses a saved fix (see Known issue) |
| `memory_add` | Saves an approved fix, tagged `FIX[topic]`, with the helper that wrote it |
| `conversation_add_message` | Records each turn with its reasoning and plan, as the decision trace |
| `memory_promote` | Moves approved fixes into the datapack's shared knowledge at the end |
| `artifact_put` | Stores the results report in the datapack |
| `datapack_metrics` | Reads Meko's own datapack figures |

Each helper calls Meko with its own `agent_id` (`crew:inbox`, `crew:operations`, `crew:meetings`), so every saved fix records which helper learned it.

## Flow for each work item

1. The helper reads the mail, task or meeting note.
2. It searches shared memory (`context_search`, confirmed with `memory_search`).
3. If an approved fix for the same topic is found, it reuses it (**3 steps**).
4. If not, it checks the policy, looks up the customer, drafts a fix and asks a person. If the person approves, the fix is saved for every helper. If rejected (item `W22`), nothing is saved (**7 steps**).
5. The turn, with its reasoning and steps, is written to the helper's Meko conversation.

## Quickstart Demo

Requires **Python 3.10+**. No third-party packages to install.

### 1. Run the offline stand-in demo (instant, no Meko install required)

```bash
python3 -m crew_shared_memory story --backend standin
python3 -m crew_shared_memory run --backend standin
```

### 2. Run against local open-source Meko

```bash
# Download meko-<version>-linux-x64.tar.gz from https://github.com/yugabyte/meko/releases and unpack it
./meko-<version>/bin/meko start --port 17777 --data-dir ./meko-data
export MEKO_BIN=$PWD/meko-<version>/bin/meko MEKO_DATA_DIR=$PWD/meko-data
python3 -m crew_shared_memory story --backend local-meko
python3 -m crew_shared_memory run --backend local-meko
```

### 3. Run against Meko Cloud

```bash
export MEKO_API_KEY=mko_tkn_...   # from cloud.mekodata.ai -> Settings -> API Keys
python3 -m crew_shared_memory run --backend meko-cloud
```

### 4. Run tests

```bash
python3 -m unittest discover -s tests -v
```

## Measured Results (Real Local Meko)

From `results/results_local-meko.md` (36 sample work items across 13 topics):

| Run | Avg steps, first time | Avg steps, repeat | Repeats reused | Reused from a different helper | Correct |
|---|---|---|---|---|---|
| Shared memory (Meko) | 7.0 | 3.13 | **23 of 23** | **22 of 23** | 36 of 36 |
| Baseline, no shared memory | 6.08 | 6.0 | 0 of 23 | 0 | 36 of 36 |

After the 12 approved fixes were promoted to shared knowledge, the Operations helper still found the Inbox helper's fix from the knowledge base.

"Steps" counts the actions a helper takes (not LLM tokens).

## Known issue

On the local Meko build, `context_search` and `memory_search` occasionally omit a newly saved fix even though `memory_get_all` lists it (3 of 23 repeats in the recorded run). The helpers fall back to `memory_get_all` when search shows no saved fix, and report how often the fallback was used.

## Repository layout

- `crew_shared_memory/mcp_client.py`: MCP client over Streamable HTTP (standard library only)
- `crew_shared_memory/layer.py`: Meko layer and labelled local stand-in
- `crew_shared_memory/agents.py`: Inbox, Operations and Meetings helpers with human approval
- `crew_shared_memory/scenario.py`: shared-memory run, baseline run, promotion and report writer
- `data/work_items.json`: 36 sample items (13 mail, 11 tasks, 12 meeting notes) across 13 topics
- `data/company_policy.md`: sample company policy for the Meko knowledge base
- `results/`: recorded outputs from real local Meko and stand-in runs
- `tests/test_shared_memory.py`: unit and integration tests

## License

MIT — see `LICENSE`.

Built by [NETIE SDN. BHD.](https://netie.ai/work/) (Penang, Malaysia).
