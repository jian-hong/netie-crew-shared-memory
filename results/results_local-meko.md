# Results: Netie Crew shared memory (Meko (local open-source, real Meko engine))

Run started 2026-12-27 22:18:43 +08 (box local time, SGT). 36 sample work items across 13 topics, handled by three helpers: Inbox (mail), Operations (tasks) and Meetings (meeting notes).

Sample data only. Selat Parts Trading and all customers are made up. The helpers use plain rules, not a language model, so 'steps' counts the actions each helper takes and 'context tokens' is an estimate (characters of retrieved context / 4), not a billed LLM token count.

| Run | Items | Avg steps, first time | Avg steps, repeat | Repeats reused from memory | Reused from a different helper | Correct answers | Avg seconds per item |
|---|---|---|---|---|---|---|---|
| Shared memory (Meko) | 36 | 7 | 3.13 | 23 of 23 | 22 | 36 of 36 | 0.137 |
| Baseline, no shared memory | 36 | 6.08 | 6 | 0 of 23 | 0 | 36 of 36 | 0.003 |

## Item by item, shared-memory run

| Item | Channel | Helper | Topic | Result | Reused from | Steps |
|---|---|---|---|---|---|---|
| W01 | mail | crew:inbox | delivery-window | solved |  | 7 |
| W02 | mail | crew:inbox | damaged-claim | solved |  | 7 |
| W03 | mail | crew:inbox | po-reference | solved |  | 7 |
| W04 | mail | crew:inbox | tail-lift | solved |  | 7 |
| W05 | mail | crew:inbox | quote-validity | solved |  | 7 |
| W06 | mail | crew:inbox | credit-note | solved |  | 7 |
| W07 | mail | crew:inbox | partial-delivery | solved |  | 7 |
| W08 | mail | crew:inbox | pallet-return | solved |  | 7 |
| W09 | mail | crew:inbox | after-hours | solved |  | 7 |
| W10 | mail | crew:inbox | substitute-sku | solved |  | 7 |
| W11 | mail | crew:inbox | stock-hold | solved |  | 7 |
| W12 | mail | crew:inbox | invoice-email | solved |  | 7 |
| W13 | task | crew:operations | delivery-window | reused | crew:inbox (memory) | 3 |
| W14 | task | crew:operations | tail-lift | reused | crew:inbox (memory) | 3 |
| W15 | task | crew:operations | partial-delivery | reused | crew:inbox (memory) | 3 |
| W16 | task | crew:operations | pallet-return | reused | crew:inbox (memory) | 3 |
| W17 | task | crew:operations | after-hours | reused | crew:inbox (memory) | 3 |
| W18 | task | crew:operations | stock-hold | reused | crew:inbox (memory) | 4 |
| W19 | task | crew:operations | substitute-sku | reused | crew:inbox (memory) | 3 |
| W20 | task | crew:operations | damaged-claim | reused | crew:inbox (memory) | 3 |
| W21 | task | crew:operations | po-reference | reused | crew:inbox (memory) | 3 |
| W22 | task | crew:operations | warehouse-bay | solved_not_saved |  | 7 |
| W23 | meeting | crew:meetings | delivery-window | reused | crew:inbox (memory) | 3 |
| W24 | meeting | crew:meetings | credit-note | reused | crew:inbox (memory) | 3 |
| W25 | meeting | crew:meetings | quote-validity | reused | crew:inbox (memory) | 4 |
| W26 | meeting | crew:meetings | invoice-email | reused | crew:inbox (memory) | 3 |
| W27 | meeting | crew:meetings | tail-lift | reused | crew:inbox (memory) | 3 |
| W28 | meeting | crew:meetings | after-hours | reused | crew:inbox (memory) | 3 |
| W29 | meeting | crew:meetings | partial-delivery | reused | crew:inbox (memory) | 3 |
| W30 | meeting | crew:meetings | substitute-sku | reused | crew:inbox (memory) | 3 |
| W31 | meeting | crew:meetings | damaged-claim | reused | crew:inbox (memory) | 3 |
| W32 | meeting | crew:meetings | pallet-return | reused | crew:inbox (memory) | 3 |
| W33 | meeting | crew:meetings | po-reference | reused | crew:inbox (memory) | 3 |
| W34 | meeting | crew:meetings | stock-hold | reused | crew:inbox (memory) | 4 |
| W35 | task | crew:operations | delivery-window | reused | crew:inbox (memory) | 3 |
| W36 | mail | crew:inbox | after-hours | reused | crew:inbox (memory) | 3 |

Repeats reused through the memory-list fallback instead of search: 3 of 23 (see README, Known issue).

## Promotion to shared knowledge

Approved fixes promoted: 12.
Check after promotion: {"item": "Tan Brothers Hardware delivery task", "mode": "reused", "reused_from": "crew:inbox", "reused_source": "knowledge_base"}
