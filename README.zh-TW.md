# claude-memory-lancedb-pro

> **給 AI agent 用的混合檢索 LanceDB 記憶系統 — [win4r/memory-lancedb-pro](https://github.com/win4r/memory-lancedb-pro) 的 Python 移植版，專為 Claude Code 整合而生。**

[English README](./README.md)

一個可以直接套到 AI agent（特別是 [Claude Code](https://claude.com/claude-code)）的長期記憶層，結合向量搜尋、BM25 關鍵字比對、RRF 融合、多階段排名、MMR 多樣性、訪問強化等技術 — 全部在本機 [LanceDB](https://lancedb.com) 跑。

**沒有伺服器、沒有 Docker、沒有外部服務**，只需要一把 OpenAI key 做 embedding（dream cycle 額外需要一個 LLM CLI 做摘要）。

---

## 為什麼有這個專案

[Claude Code](https://claude.com/claude-code) 內建檔案記憶（`CLAUDE.md` + project memory 目錄），但缺**跨 session 的向量回想能力**。如果你想要 agent 記得三週前另一個 session 裡做的決策，光靠檔案是辦不到的。

[win4r/memory-lancedb-pro](https://github.com/win4r/memory-lancedb-pro) 是一個非常出色的 OpenClaw plugin（TypeScript 寫的），用混合檢索 pipeline 解決了這個問題。**這個 repo 是該 pipeline 的 Python 重新實作**，包裝成 standalone CLI + Python library，並且原生支援 Claude Code 整合：

- **SessionEnd + PreCompact hooks** — 每次對話結束或 compact 時自動把 transcript 摘要進向量庫，完全不用手動操作
- **Dream cycle cron** — 補漏用的 fallback，處理 hook 沒接到的情況（SIGKILL、當機、重開機）
- **CLAUDE.md 自動回想** snippet
- **可選的 Stop hook** — 每輪追加一行 raw log（適合 grep 歷史；cleanup 會定期清）
- **可選的 Discord webhook** 通知

如果你已經在跑 OpenClaw，請用原版的 TypeScript plugin。如果你用的是純 Claude Code（或任何其他需要記憶層的 AI agent），這個 repo 就是給你的。

---

## 功能

| 功能 | 細節 |
|---|---|
| **混合檢索** | 向量搜尋 + BM25 關鍵字比對，RRF 融合 |
| **多階段排名** | 新近度加成、重要性加權、長度正規化、時間衰減 |
| **訪問強化** | 常被取用的記憶衰減較慢（最多延長 3 倍 half-life）|
| **MMR 多樣性去重** | 避免 top-k 結果過於相似 |
| **寫入時 cosine 去重** | 防止存入語意接近的重複條目 |
| **Query expansion** | 俗語 → 技術詞對應（可自訂）|
| **雜訊過濾** | 過濾掉 agent 的「我不知道」、meta 問題、寒暄 |
| **純本機儲存** | LanceDB 在硬碟上，完全沒伺服器 |
| **Dream cycle** | 每天無人值守自動摘要 Claude Code transcript |

---

## 快速開始

```bash
# 1. Clone 並安裝
git clone https://github.com/luna61ouo/claude-memory-lancedb-pro
cd claude-memory-lancedb-pro
./install.sh

# 2. 設定你的 OpenAI key
$EDITOR ~/.config/cmlp/config.env   # 設定 OPENAI_API_KEY=sk-...

# 3. 啟動 venv 並載入 config
source venv/bin/activate
set -a && source ~/.config/cmlp/config.env && set +a

# 4. 初始化資料庫
cmlp init

# 5. 寫入並回想一條記憶
cmlp store --text "正式環境的 Postgres connection pool 上限是 20" --category fact
cmlp recall "postgres pool 大小是多少？"
```

---

## CLI 指令

```
cmlp init                          初始化 LanceDB 資料庫
cmlp store --text "..." [opts]     寫入記憶
cmlp recall "query" [--limit N]    搜尋記憶
cmlp dream [--date YYYY-MM-DD]     執行 dream cycle（預設處理昨天）
cmlp extract <file.jsonl>          從 transcript 擷取對話文字
cmlp stats                         顯示資料庫統計
```

也可以直接呼叫 module：`python -m cmlp.search "query"`、`python -m cmlp.dream` 等。

---

## 設定

所有設定都透過環境變數（通常從 `~/.config/cmlp/config.env` 載入）。完整清單見 [`config.example.env`](./config.example.env)。

唯一**必填**的是 `OPENAI_API_KEY`（給 embedding 用）。其他都有合理預設值。

| 環境變數 | 預設值 | 用途 |
|---|---|---|
| `OPENAI_API_KEY` | *(必填)* | OpenAI key 給 embedding 用 |
| `CMLP_DB_PATH` | `~/.local/share/cmlp/lancedb` | LanceDB 資料庫位置 |
| `CMLP_TABLE_NAME` | `memories` | Table 名稱 |
| `CMLP_EMBEDDING_MODEL` | `text-embedding-3-small` | OpenAI embedding 模型 |
| `CMLP_EMBEDDING_DIM` | `1536` | Embedding 維度 |
| `CMLP_TRANSCRIPT_DIR` | `~/.claude/projects` | Dream cycle 找 transcript 的位置 |
| `CMLP_SUMMARIZER_CMD` | `claude` | Dream cycle 用的 LLM CLI |
| `CMLP_DISCORD_WEBHOOK` | *(空)* | 可選的 Discord 通知 webhook |

要調整檢索 pipeline 參數（RRF weight、half-life、MMR threshold 等），見 [`docs/tuning.md`](./docs/tuning.md)。

---

## Claude Code 整合

這個專案最大的價值就是它能直接接到 [Claude Code](https://claude.com/claude-code) 上當作**跨 session 持久記憶層**。整合有三個核心部分（再加可選項）：

1. **CLAUDE.md 的 auto-recall** — 你的 agent 在回答「之前我們聊過...」之前先搜記憶
2. **SessionEnd + PreCompact hooks** — 每次對話結束（`Ctrl+D` / `/exit` / `/clear` / `/new`）或 compact（`/compact` 或 auto），transcript 會在背景摘要進向量庫。完全不用手動。
3. **Dream cycle cron** — hook 沒接到的情況（SIGKILL、當機、重開機）由這個補漏。Cosine dedup 讓 hook + cron 同時跑也不會產生重複記憶。

完整 step-by-step 設定見 **[`docs/claude-code-integration.md`](./docs/claude-code-integration.md)**。

範例片段在 [`examples/claude-code/`](./examples/claude-code/)。

---

## 架構

要深入了解檢索 pipeline 怎麼運作（每個階段為什麼存在），見 [`docs/architecture.md`](./docs/architecture.md)。

```
query
  │
  ▼
[1] 俗語擴展 ──► expanded query
  │
  ▼
[2] OpenAI embedding ──► vector
  │
  ▼
[3] LanceDB 向量搜尋 (top 40) ──► candidates
  │
  ▼
[4] BM25 關鍵字比對 ──► (vec_score, bm25)
  │
  ▼
[5] RRF 融合 ──► fused
  │
  ▼
[6] 多階段排名
       ├─ + 新近度加成
       ├─ × 重要性權重
       ├─ × 長度正規化
       └─ × 時間衰減（含訪問強化）
  │
  ▼
[7] 雜訊過濾 + 最低分數截斷
  │
  ▼
[8] 排序 + MMR 多樣性去重
  │
  ▼
[9] 寫回 accessCount + lastAccessTime
  │
  ▼
top-k 結果
```

---

## Credits 致謝

這個專案是 [**win4r/memory-lancedb-pro**](https://github.com/win4r/memory-lancedb-pro) 的 Python 重新實作，原專案是 [@win4r](https://github.com/win4r) 寫的 OpenClaw plugin（TypeScript）。所有檢索 pipeline 設計 — 向量 + BM25、RRF 融合、含訪問強化的多階段排名、MMR 多樣性 — 的功勞都歸給原專案。

這個 Python 移植版存在的理由：
- 很多 Claude Code 使用者沒在跑 OpenClaw，無法直接用原 plugin
- Standalone Python library 比較容易嵌入非 OpenClaw 的 AI workflow
- 原生 Claude Code 整合（Stop hook、dream cron、slash command）需要一級支援

如果你在跑 OpenClaw，請優先使用原版的 TypeScript plugin。

---

## License

[MIT](./LICENSE) — 跟原專案一致。

---

## Contributing 貢獻

歡迎 issue 和 PR。提 PR 之前：
- 檢索 pipeline 行為要跟 `win4r/memory-lancedb-pro` 預設值對齊，除非有明顯改進（先開 issue 討論）
- 新功能要附測試
- User-facing 變更要同時更新 `README.md` 和 `README.zh-TW.md`
