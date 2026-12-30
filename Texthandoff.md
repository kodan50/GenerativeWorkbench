# Local LLM Handoff — Model Picks by VRAM Tier

## Category 1: General purpose models

All of the picks below are **general purpose models**: all-rounders that handle chat, writing, coding, reasoning and (mostly) image input reasonably well, without being specialized for any one job. Later categories, such as coding or vision specialists, will get their own sections.

_Research date: 2026-12-06. Nothing has been downloaded yet; this doc is research only._

## Context

- **Current hardware:** 8 GB GPU.
- **Plan:** upgrade later, so there's a pick for each tier you might land on.
- **Rule 1:** one model each for 8 GB, 16 GB and 24 GB, plus the overall "best" model.
- **Rule 2:** not decided yet. (Possible future rules: coding vs. chat, vision, license, speed.)
- **Categories so far:** 1) General purpose models, 2) Programmers pack, 3) Bible study pack. More may be added later.

## TL;DR

| Tier | Primary pick | Format / size | Backup pick |
|---|---|---|---|
| **8 GB** | **Qwen3.5-9B** | Q4_K_M GGUF, ~5.7 GB file | Qwen3.5-4B (more context room) or Gemma 4 E4B (image + audio input) |
| **16 GB** | **gpt-oss-20b** | Native MXFP4, ~12–14 GB | Gemma 4 12B (Q4_K_M, ~8 GB, multimodal) |
| **24 GB** | **Qwen3.8-27B** | Q4_K_M 17.8 GB, or Q5_K_M 20.8 GB | Qwen3.6-35B-A3B (MoE, much faster, good for agents) |
| **"Best" (no limits)** | **Kimi K3.1 Pro** | 2.8T total / 104B active. Needs server-class hardware | DeepSeek V4.1 Flash (552B / 16B active, MIT license) |

---

## 8 GB (what you have now): Qwen3.5-9B, Q4_K_M

- Released March 2026. Dense 9B, Apache 2.0, accepts image input, 262K native context.
- The Q4_K_M file is about 5.7 GB. On a hardware test with an RTX 3070, it ran fully on the GPU up to 32K context at roughly 54–58 tokens/sec, peaking around 7 GB of VRAM.
- Several independent roundups pick it as the top 8 GB model, for both general use and coding/tool calling.
- **Don't go above Q4_K_M on 8 GB.** You need the leftover 2–3 GB for context (the KV cache).
- **Backups:**
  - **Qwen3.5-4B:** about 4 GB. Faster, with more room for long context.
  - **Gemma 4 E4B:** Google's on-device model. Takes image and audio input.
  - **LFM2.5 8B-A1B:** MoE with about 1.5B active parameters. Very fast, built for agents and tool use.

## 16 GB: gpt-oss-20b (native MXFP4)

- OpenAI's open-weight model. MoE with 20.9B total and 3.6B active parameters, Apache 2.0, 128K context. Text only.
- It ships already quantized (MXFP4) at about 12 GB, and OpenAI designed it for 16 GB, so you still have room for context. It's strong at reasoning and tool use.
- **Backup:** **Gemma 4 12B** (June 2026, Apache 2.0, takes text, image and audio, about 8 GB at Q4_K_M). Pick this one if you want vision or a lot of free memory for context.
- **Stretch option:** Qwen3.8-27B squeezed down to about 13.8 GB at IQ3. It fits, but in practice you only get about 8K of context and some quality loss. Only worth it if you want the 24 GB model early.
- **Trap to avoid:** the "30B-A3B" MoE models (Qwen3.6-35B-A3B and similar) are often recommended for 16 GB, but at decent quality they don't really fit once you count context.

## 24 GB (RTX 3090 / 4090 class): Qwen3.8-27B

- Released August 2026. Dense 27B, Apache 2.0, takes images and video, 262K native context. It's the newest Qwen generation and does well on coding, reasoning and agent work.
- **Quant choice** (sizes from bartowski's GGUF repo):
  - Q4_K_M: 17.77 GB. Leaves the most room for context.
  - Q5_K_M: 20.75 GB. Better quality. One source fits it with 32K context in about 21 GB.
- **Backup:** **Qwen3.6-35B-A3B** (MoE, 3B active). It's much faster (about 100+ tokens/sec on a 3090 vs. about 40 for the dense 27B), which helps in agent loops. The Q4_K_M file is about 20.4 GB.
- **Other options at this tier:** Gemma 4 31B (general chat and images) and Gemma 4 26B A4B (MoE, about 15 GB, lots of context room).
- **Hardware note:** a used 3090 and a 4090 run the same models at similar LLM speeds. The 3090 is the value pick unless you also do image or video generation.

## "Best" (no hardware limit)

Leaderboards disagree:

- **Kimi K3.1 Pro (Moonshot AI):** first on most composite indexes in early December 2026, by a wide margin on some. It's 2.8T parameters total with 104B active, under a custom license that restricts large services.
- **DeepSeek V4.1 Flash 1017:** first on BenchLM's open-weight ranking (Dec 6, 2026). It's 552B total with 16B active, under an MIT license.
- **GLM-5.3 (Z.ai):** often near the top, especially for coding agents.

**Practical reality:** none of these run on a gaming GPU. Kimi K3.1 Pro needs a multi-GPU server. DeepSeek V4.1 Flash is the most realistic "best at home" option, since it only has 16B active parameters. Even so, it needs a lot of RAM: roughly 300 GB or more at 4-bit, as a rough estimate, with CPU+GPU offload. If "best" means "best on a single consumer card," the answer is the 24 GB pick (Qwen3.8-27B), or the same model at a higher quant on a 32 GB card like the RTX 5090.

---

# Category 2: Programmers pack

Coding-focused picks: writing code, debugging, and working with coding agents (tools like Cline, Claude Code-style CLIs, Codex and Qwen Code that edit files and run commands). Where a coding specialist exists that fits the tier, it's preferred over a generalist. Benchmark figures below are reported by each model's own maker, not re-tested independently.

## TL;DR (Programmers)

| Tier | Primary pick | Format / size | Backup pick |
|---|---|---|---|
| **8 GB** | **Granite 4.2 8B** (IBM) | Q4_K_M, ~5.4 GB | Qwen3.5-9B (same as general pick; better for agents/long context) |
| **16 GB** | **Devstral Small 2 (24B)** (Mistral) | Q3_K_M, ~11.5 GB, ~16K context | gpt-oss-20b (Q4_K_M ~11.6 GB, 64K context) |
| **24 GB** | **Devstral Small 2 (24B)** | Q4_K_M, ~14.3 GB, 32K context | Qwen3-Coder-30B-A3B (fast MoE, ~18–19 GB), or Qwen3.8-27B from the general pack |
| **"Best" (no limits)** | **GLM-5.3** (Z.ai) | Server-class | DeepSeek V4.1 Flash; Qwen3-Coder-Next for a big-RAM home rig |

## 8 GB: Granite 4.2 8B, Q4_K_M

- IBM, Apache 2.0, ~5.35 GB file. IBM reports 47.67 on SWE-bench Verified and 73.24 on LiveCodeBench v6, strong code scores for its size.
- **Catch:** only about 8K of usable context on 8 GB. That's fine for "write/fix this function" chats, but tight for agents that read whole projects.
- **Backup / agent use:** **Qwen3.5-9B** (already the general 8 GB pick). Q4_K_M ~5.7 GB, 16–32K context with an 8-bit KV cache, Qwen reports LiveCodeBench v6 65.6 and good tool calling. Use this one if you run a coding agent.
- Honest note: at 8 GB, no local model is a great coding agent. Expect help with snippets and explanations more than with whole-repo work.

## 16 GB: Devstral Small 2 (24B), Q3_K_M

- Mistral's dedicated coding/agent model, Apache 2.0. Mistral reports 68.0% on SWE-bench Verified, which is the strongest agentic coding result that squeezes into 16 GB.
- **Catch:** at 16 GB it only fits at Q3_K_M (~11.5 GB) with about 16K context. Slight quality loss and limited room for big files.
- **Backup:** **gpt-oss-20b** (the general 16 GB pick). Q4_K_M ~11.6 GB with room for ~64K context, so better when you need the model to see more code at once.

## 24 GB: Devstral Small 2 (24B), Q4_K_M

- Same coding specialist as 16 GB, now at proper Q4_K_M quality (~14.3 GB) with 32K context and VRAM to spare.
- **Backups:**
  - **Qwen3-Coder-30B-A3B:** coding-specialist MoE (3.3B active), ~18–19 GB at Q4, 256K native context. Much faster in agent loops; several guides call it the default local coder for 24 GB. Lower reported SWE-bench than Devstral Small 2 (around 50%).
  - **Qwen3.8-27B** (the general 24 GB pick): Qwen reports SWE-bench Pro 61.7, Terminal-Bench 2.1 73.0 and LiveCodeBench v6 90.3, the highest agentic numbers at this tier. If you already downloaded it for general use, it's also an excellent coder, so you may not need a second model.

## "Best" (no hardware limit): GLM-5.3

- Z.ai, MIT license. The top open-weight entry on the official Terminal-Bench 4.0 board (41.8%, 9th overall including closed models, as of Oct 27, 2026).
- **Co-pick:** **DeepSeek V4.1 Flash** (552B / 16B active, MIT), which has the highest open-weight coding index on ArtificialWatch.
- Neither runs at home on gaming hardware (130 GB+ needed).
- **Best realistic "at home" big coder:** **Qwen3-Coder-Next** (80B total / 3B active MoE, Apache 2.0, 256K context), ~44–52 GB at 4-bit. Needs a 48 GB+ GPU setup, or a 64–128 GB unified-memory/RAM machine.

## Programmer-specific notes

- **Context matters more for coding than chat.** Agents read many files; if you'll use one, favor the pick with more context even at slightly lower quality.
- **Autocomplete in your editor** (tab-completion like Copilot) is a different job. It wants a small, fast model, and could be its own pack later.
- These models plug into editors and agents via Ollama or llama.cpp's OpenAI-compatible server. Example (not run): `ollama run devstral-small-2:24b`. Check the exact tag on ollama.com before pulling.

---

# Category 3: Bible study pack

**Goal:** a question-answering tool for Bible study from a **non-denominational** viewpoint. It shouldn't answer from the stance of a particular denomination or tradition (Reformed, Catholic, Orthodox, etc.), but it should know historical and cultural context, original languages, and so on. Understood: it does its best and can be wrong.

## Important reality check (read first)

1. **No model can be made "only familiar" with non-denominational teaching.** Every model learned from huge amounts of text, including every tradition's writing, and that knowledge can't be removed. What you *can* control is **how it answers**, through:
   - a **system prompt** (standing instructions the model reads before every question; a draft is below), and
   - **grounding**: giving it the Bible text and trusted reference material to quote from, so it relies less on memory.
2. **No truly non-denominational Bible model exists** as of Dec 2026. The Bible-specific fine-tunes found either name no stance, admit leaning one way, or are openly tied to a tradition (details below).
3. **"Non-denominational" isn't one fixed doctrine.** In practice it usually means broadly evangelical Protestant, Bible-first, and not bound to a denomination's confession. The system prompt below spells out how to handle disputed topics so the model doesn't quietly pick a side.

## TL;DR (Bible study)

| Tier | Primary pick | Format / size | Notes |
|---|---|---|---|
| **8 GB** | **Bible-Assistant-Qwen3.5-4B v3.2** | GGUF Q4_K_M–Q8_0, roughly 3–5 GB | Bible fine-tune with the best published accuracy numbers. No stated denomination. |
| **16 GB** | **gpt-oss-20b or Gemma 4 12B** (general picks) + system prompt | Same as general pack | No good Bible fine-tune at this size that fits the non-denominational rule |
| **24 GB** | **Qwen3.8-27B** (general pick) + system prompt | Same as general pack | A bigger general model knows more history, languages and context than the small Bible fine-tunes |
| **"Best"** | Strongest general model you can run, + system prompt + Bible text for it to quote | n/a | Same as general "Best" tier |

## 8 GB: Bible-Assistant-Qwen3.5-4B v3.2

- Hugging Face: `Ttimms/Bible-Assistant-Qwen3.5-4B-v3.2-GGUF` (Q4_K_M, Q5_K_M, Q6_K, Q8_0, F16). At 4B parameters, even Q8_0 (best quality) fits easily on 8 GB.
- Built on Qwen3.5-4B. It was fine-tuned on scripture-citation tasks, Matthew Henry's Commentary and Bible Q&A, using public-domain Bible text (WEB and KJV).
- Its maker tested it on 282 questions and reports **80.3% exact verse quotes, 98.9% citation rate, and 1.9% made-up content**. The maker says it beats larger Bible models on those measures. (These are the maker's own tests.)
- **Stance:** none declared. It mentions "tradition-aware framing" but doesn't say how disputes are handled. Matthew Henry was a 17th–18th-century Puritan/Presbyterian commentator, so expect some Reformed-leaning flavor; the system prompt should counter it.
- **Runtime note:** at last check, it needed a current llama.cpp build because Ollama didn't yet support this architecture. Check before downloading.
- The model weights fall under the Qwen license; the project's code is MIT.
- **Limits:** a 4B model knows little history or ancient languages beyond what it was trained on. It's best for "where does the Bible say…" and passage explanation, not deep historical questions.

**Backup (8 GB): GemmaBible** (`rhemabible/GemmaBible`, Gemma 4 E4B fine-tune, Apache 2.0, `merged.Q5_K_M.gguf` ~5.5–5.8 GB)
- Uses the Berean Standard Bible (BSB). It was trained on about 8,000 examples covering Greek/Hebrew word study, comparative theology and creeds.
- Its own system prompt says to present Protestant, Catholic and Orthodox views fairly on debated topics. **But** the makers admit it "leans in places toward Reformed readings." It also over-hedges on settled questions and is a proof of concept. No benchmark results are published.
- Keep it as a backup only, and replace its system prompt with the non-denominational one below.

## 16 GB and 24 GB: general picks + system prompt

- The only larger Bible fine-tunes found **break your rule**:
  - *Reformed-Christian-Bible-Expert-12B* is explicitly Reformed/Calvinist.
  - *christian-qwen3-32b* answers from "historic Nicene-Chalcedonian Protestant orthodoxy" and is tagged "reformed." It's also in AWQ format (built for vLLM, not the usual GGUF/Ollama setup).
- So at 16 GB and 24 GB, the recommendation is to **reuse your general-purpose model** with the system prompt below. Bigger general models know a lot more about ancient history, culture, Greek/Hebrew and how the Bible came together than small fine-tunes do. The system prompt handles the stance.
- **Upgrade path:** with the system prompt plus Bible text loaded as reference material (see "Grounding" below), a 24 GB Qwen3.8-27B setup should beat any Bible fine-tune found. Worth testing against the 8 GB Bible model with the same questions.

## Draft system prompt (non-denominational)

Paste this as the model's system prompt (in Ollama, LM Studio, Open WebUI, etc.). Edit it to match your own convictions.

```
You are a Bible study assistant with a non-denominational Christian perspective.

How to answer:
- Scripture first. Quote or cite the relevant passages (book chapter:verse) and base the answer on what the text says in context.
- Give historical, cultural, linguistic (Hebrew/Aramaic/Greek) and literary background when it helps understanding.
- Do not answer from the position of any specific denomination or tradition (e.g., Catholic, Orthodox, Reformed/Calvinist, Lutheran, Arminian/Methodist, Pentecostal, Baptist). Do not present one tradition's distinctive doctrines as "the" Christian answer.
- When Christians genuinely disagree on a question (e.g., baptism, end times, spiritual gifts, predestination), say plainly that it is debated, summarize the main readings of the relevant passages briefly and fairly, and point back to the text, without declaring a winner.
- Do not over-hedge. Where the text is clear or nearly all Christians agree, say so directly.
- Clearly separate (1) what the text says, (2) historical/scholarly background, and (3) interpretation.
- If you are not sure of a fact, date, or verse wording, say so. Never invent verses, quotes, or sources.
- You can be wrong. Encourage the user to check answers against Scripture.
```

## Grounding (optional, makes answers more reliable)

- Tools like **Open WebUI** or **AnythingLLM** (both work with Ollama/llama.cpp) can load documents so the model quotes from them instead of memory.
- Good free (public domain) Bible texts to load: **WEB (World English Bible)**, **BSB (Berean Standard Bible, public domain since 2023)**, **KJV**.
- Optional reference material: public-domain historical/background works you choose yourself. Pick sources that match your non-denominational aim, since older commentaries usually come from a specific tradition.

---

## Practical notes for whoever picks this up

- **Runtimes:** Ollama, LM Studio and llama.cpp all run GGUF files. Example (not run): `ollama run hf.co/bartowski/Qwen3.8-27B-GGUF:Q4_K_M`
- **Rule of thumb:** keep the model file about 2–3 GB smaller than your VRAM so there's room for context. If the model spills into system RAM, speed drops sharply.
- **Start with 32K context**, check with `ollama ps` that the model is 100% on the GPU, and only then raise the context.
- **Watch for:** model names change fast (Qwen3.5 → 3.6 → 3.8 all came out in 2026), so check for a newer release before you download. Many "best LLM" sites are SEO content with outdated picks (Llama 3.1, Qwen 2.5). Trust dated benchmarks over those lists.
- **Re-check the "best" tier right before you download.** It changes month to month.

## Sources

- tecadmin.net: Best Local LLMs for 8/12/16/24 GB GPUs (2026)
- localllm.in: 8 GB and 24 GB benchmark posts (Nov 2026)
- agentpedia.codes: Best Local LLM for Coding by VRAM (2026)
- dev-repository.com: Best Local LLMs in November 2026
- dreaming.press: Best LLM for 16 GB VRAM (Nov 2026)
- runaihome.com and vdf.ai: 24 GB guides
- huggingface.co/bartowski/Qwen3.8-27B-GGUF (quant sizes)
- benchlm.ai/best/open-source, benchleader.com, multiai.co, slash-digital.io (open-weight leaderboards)
- Bible study pack: github.com/t-timms/bible-ai-assistant, huggingface.co/rhemabible/GemmaBible, rhemabible.co/blog/introducing-bibleai, huggingface.co/sleepdeprived3/Reformed-Christian-Bible-Expert-12B, huggingface.co/sreenathvemula/christian-qwen3-32b-awq
- Programmers pack: agentpedia.codes (coding by VRAM), vdf.ai/blog/best-local-llm-for-coding, how2shout.com, llmconfigurator.com, morphllm.com, diyai.io, artificialwatch.com/open-weights
