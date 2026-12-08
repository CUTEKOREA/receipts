# receipts

**Every sentence gets a receipt.**

AI 답변, 기사, 연구 메모, 마케팅 초안을 문장마다 확인합니다. 판정과 출처 링크, 스크립트가 출처 페이지에서 대조한 인용문을 HTML 한 페이지에 모읍니다.

[English](README.md)

![receipts on an AI answer](docs/hero.png)

**확인 전**
```text
귀도 반 로섬(Guido van Rossum)은 1989년 12월 네덜란드 CWI에서 Python 개발을 시작했습니다. ([Python FAQ](https://docs.python.org/3/faq/general.html#why-was-python-created-in-the-first-place): "during the Christmas holidays in 1989")
```

**확인 후**
```text
⚠️ s1
flags: cited_quote_missing · The fact holds (CWI, Christmas 1989), but the words in the answer's own quote are not on the FAQ page: the FAQ says "During the 1989 Christmas holidays".
```

## 설치

```bash
npx skills add CUTEKOREA/receipts
```

에이전트의 스킬 폴더에 직접 복제해도 됩니다.

```bash
git clone https://github.com/CUTEKOREA/receipts ~/.claude/skills/receipts
```

Codex에서는 대상 경로를 `~/.codex/skills/receipts`로 바꾸세요.

`npx skills add <로컬 경로> --agent claude-code`로 설치해 `.claude/skills/receipts/SKILL.md`가 생기는 것까지 확인했습니다.

웹 검색이 가능한 에이전트와 네트워크에 접근할 수 있는 Python 3.9+가 필요합니다. 기본은 표준 라이브러리이고, PDF 출처를 읽을 때만 선택적으로 [pypdf](https://pypi.org/project/pypdf/)(BSD, 순수 Python)를 씁니다.

```bash
pip install pypdf   # 선택: PDF 출처의 인용을 확인할 수 있게 됩니다
```

## 사용

```text
receipts this: <paste text>
```

```text
fact-check draft.md with receipts
```

결과는 `receipts-out/receipts.html`에서 확인합니다. 문장마다 판정이 붙고, 클릭하면 출처의 인용문을 볼 수 있고, 「show on page」를 누르면 원문이 그 인용 위치로 열립니다. 원문은 고치지 않고 확인할 부분을 표시합니다.

PR 코멘트나 메신저에 붙일 때는 `render.py receipts.json --format md`로 짧은 Markdown 요약(문장별 판정 한 줄, 이어서 확인할 문장 목록)을 출력합니다. `--format json`은 같은 내용을 CI용 JSON으로 냅니다. `verify.py` 종료 코드는 그대로이며, `.github/workflows/test.yml`이 push와 PR마다 시험과 평가를 돌립니다.

## 근거를 확인하는 과정

1. **문장 나누기.** 스크립트가 입력을 문장 단위로 나눕니다.
2. **출처 찾기.** 에이전트가 각 주장을 확인할 1차 출처를 찾습니다.
3. **원문 복사하기.** 에이전트가 받은 출처에서 연속된 구절을 그대로 복사합니다.
4. **인용 대조하기.** `verify.py`가 URL을 직접 다시 받아 그 구절이 페이지에 있는지 확인합니다.

**인용문은 에이전트가 고릅니다. 실제로 있는 문구인지는 스크립트가 판단합니다.**

가짜 인용은 검증된 근거로 인정되지 않습니다. 검증을 통과한 근거가 없고 받은 페이지에 인용문도 없다면, 판정은 ⚠️가 되고 `fake_receipt`가 붙습니다.

입력에 이미 들어 있는 인용도 검사합니다. 인용된 페이지를 모두 받았는데 어느 페이지에도 해당 문구가 없으면 `cited_quote_missing`이 붙고 ✅를 받을 수 없습니다.

**데이터 영수증.** 데이터베이스에서 나온 수치는 인용할 문장이 없습니다. 에이전트가 API 질의와 값의 경로를 영수증으로 적으면, 스크립트가 질의를 직접 돌려 값을 대조합니다. API 키는 환경변수에만 둡니다.

**보관본(선택).** `verify.py --archive`를 붙이면 확인된 출처를 웹 아카이브(Wayback Machine)에 저장하고 링크를 남깁니다. 나중에 페이지가 바뀌어도 근거가 남습니다. URL이 archive.org로 전송되고 보관본은 공개되므로 기본값은 꺼짐입니다.

**고친 원고 재검사.** `split.py --previous 이전.json`을 쓰면 바뀌지 않은 문장의 판정과 근거를 그대로 가져오므로, 새로 쓰거나 고친 문장만 확인하면 됩니다. 근거는 모두 다시 받아 대조합니다.

**산술 검사.** 「이 넷이 전체의 94.5%」처럼 본문 숫자로 계산되는 문장은 스크립트가 다시 계산합니다. 앞에 적힌 수치를 더하면 95.7%라면, 출처 없이도 ❌ `math_mismatch`가 붙습니다.

**SSRF 가드.** 영수증 URL은 검사할 글에서 오므로, 내려받기 스크립트는 첫 요청과 모든 리다이렉트에서 내부 주소(루프백·사설망·클라우드 메타데이터)를 거부하고 그 이유를 `fetch_failed`로 기록합니다.

**언어와 판정 글자.** 페이지의 `<html lang>`은 본문 언어를 따릅니다(receipts.json의 `language` 필드가 우선이고, 없으면 문자 비율로 한국어·일본어·중국어를 판별). 본문이 한국어·일본어·중국어이면 제목줄·판정·도장·꼬리말 같은 화면 문구도 그 언어로 나옵니다. 판정은 이모지 옆에 글자로도 적히고 화면 낭독기는 그 글자를 읽습니다.

**부분 주장.** 사실이 여러 개 담긴 문장은 구절별로 `claims`를 적고 각 구절에 해당 영수증을 연결할 수 있습니다. 문장 판정 규칙은 그대로라 일부만 입증된 문장은 여전히 ⚠️이지만, 화면에는 「Partly backed(부분 근거)」로 표시되고 구절마다 자기 판정 색이 칠해집니다. 입증된 부분이 근거 없는 부분과 똑같아 보이지 않습니다.

## 판정

| 표시 | 뜻 |
|---|---|
| ✅ | 모델이 주장을 뒷받침한다고 판단한 인용문을 스크립트가 출처 페이지에서 확인했습니다. |
| ⚠️ | 근거 부족 또는 미검사입니다. 근거를 검증하지 못했거나 입력의 인용문이 출처에 없는 경우도 포함합니다. |
| ❌ | 모델이 주장과 모순된다고 판단한 인용문을 스크립트가 출처 페이지에서 확인했습니다. |
| · | 의견, 예측, 배경 설명, 질문처럼 사실 확인 대상이 아닌 문장입니다. |

`claims`에 입증된 구절이 있는 ⚠️ 문장은 **partly backed(부분 근거)**로 표시됩니다. 정확한 적용 규칙은 [스키마](docs/schema.md)에, 바뀐 점은 [CHANGELOG.md](CHANGELOG.md)에 있습니다.

## 예시

웹에 접근하지 않고 기억으로 작성한 실제 AI 답변을 확인했습니다. 답변은 Codex(`gpt-6.1-sol`)가 작성했고, Claude Code(Opus 5.5)가 2026-12-07에 검사했습니다.

| 입력 | 문장 수 | ✅ | ⚠️ | ❌ | HTML |
|---|---:|---:|---:|---:|---|
| 영어 Python 역사 답변: 출시 설명에 없는 인용문 | 6 | 5 | 1 | 0 | [열기](examples/python-history-en/receipts.html) |
| 영어 Webb 답변: 비용 수치를 PDF 1차 출처로 확인 | 6 | 6 | 0 | 0 | [열기](examples/jwst-llm-answer/receipts.html) |
| 한국어 Python 역사 답변: FAQ에 없는 인용문 | 6 | 5 | 1 | 0 | [열기](examples/python-history-ko/receipts.html) |
| 한국어 KTX 답변: 근거가 있는 내용과 없는 세부사항이 섞인 문장 | 6 | 5 | 1 | 0 | [열기](examples/ktx-ko/receipts.html) |

[입력과 실행 내역](examples/README.md)

## 평가

서로 다른 두 평가입니다. 결과를 합산하지 않습니다.

| 평가 | 범위 | 기록된 결과 |
|---|---|---|
| 검증기 결정적 평가 | 합성 페이지 6개, 사례 48개 | **48/48** 통과; 실제 인용 허용 **16**; 가짜 인용 탐지 **28** |
| 심은 오류 종단 평가 | 초안 3개, 심은 오류 9개 | **9/9** 탐지; ⚠️로만 탐지 **0**; 오탐 **0**; 정상 주장 중 근거 미확보 **0**; 가짜 근거 **0** |

검증기 평가는 문자열 대조만 측정합니다. 에이전트가 알맞은 출처를 고르는지는 측정하지 않습니다. 모델과 네트워크를 쓰지 않으므로 몇 번을 돌려도 결과가 같습니다.

종단 평가는 **2026-12-07**, **Codex CLI 0.172.0**, **gpt-6.1-sol**, 추론 수준 **medium**, 네트워크 사용 조건으로 진행했습니다. 각 사례는 **1회** 실행했습니다. 검사 실행에는 정답 파일이 제공되지 않았습니다.

이 실행의 근거 **25개 중 25개**가 `verified`를 받았습니다.

한 모델로 한 번씩 실행했으므로 정확도를 입증하는 결과는 아닙니다. 오류를 심은 초안은 스킬 작성자가 만들었지만, 검사 실행은 오류 내용을 알지 못했습니다.

**웹 검색만 쓴 경우와 비교.** 초안 10개(심은 오류 11개)를 같은 모델(Claude Sonnet)로 두 번 검사했습니다. 한 번은 스킬로, 한 번은 웹 검색만 쓰고 출처마다 인용문을 적게 했습니다. 두 쪽 모두 **11/11**을 잡았고 오탐은 **0**이었습니다. 오류를 더 잡지는 못했다는 뜻입니다. 차이는 근거에 있었습니다. 웹 검색만 쓴 쪽의 인용 **55개 중 17개**는 실제 페이지에 없었습니다(검색 요약, 바꿔 쓴 문장, 깨진 페이지에서 재구성한 문장). 스킬에서는 페이지에 없는 인용이 판정의 근거가 될 수 없습니다. 쪽마다 1회 실행입니다(`python3 evals/live10/compare.py`).

네트워크나 모델 없이 채점을 재현할 수 있습니다.

```bash
python3 evals/score.py
```

[전체 결과와 한계](evals/RESULTS.md)

## 다른 도구와의 차이

**2026-12-07**에 기록한 비교입니다. 별 수는 같은 날 GitHub API에서 확인한 값입니다. 비교표는 원문 그대로 싣습니다.

| Project | What it does well | Where receipts differs |
|---|---|---|
| [conorbronsdon/fact-check](https://github.com/conorbronsdon/fact-check) (0★) | Careful refute-first claim log, planted-error evals, a quote checker against a local transcript. | Its source URLs are not re-checked after a run (its PROOF.md says so). receipts re-fetches every cited URL and checks the quote is on the page. |
| [SerhiiKorniienko/bullshit-detector](https://github.com/SerhiiKorniienko/bullshit-detector) (164★) | Claim-by-claim checks of videos, articles and PDFs, an HTML report card, a published eval. | Its sources are links, not checked quotes, and its eval is model-judged. receipts' verifier eval is deterministic. |
| [himanshu5trpth/citation-receipts](https://github.com/himanshu5trpth/citation-receipts) (4★) | Character-verified excerpts for citations in LaTeX/Markdown manuscripts, offline HTML matrix. | You supply the source files; nothing is fetched from a URL. receipts works on any pasted text and fetches the sources itself. |
| [NousResearch hermes-agent grounded-citations](https://hermes-agent.nousresearch.com/docs/user-guide/skills/bundled/research/research-grounded-citations) | Rejects quotes that are not verbatim in the evidence text. | The agent saves the evidence file itself, so the evidence can be wrong. receipts' `verify.py` fetches the page fresh and ignores agent-saved copies. |
| [MetamoL/verified-research](https://github.com/MetamoL/verified-research) (0★) | A research skill: every claim in the answer it writes carries a verbatim footnote quote that a script checks against the fetched source; PDFs via optional pdfminer.six. | It governs answers the agent writes itself. receipts audits text you already have: every sentence of the pasted text gets a verdict, a source and a checked quote, rendered as one HTML page. |
| [OrenSegal/cited](https://github.com/OrenSegal/cited) (0★) | Re-fetches the pages an existing draft cites and flags claims whose words, numbers or names are not on them; HTML certificate, JSON, deterministic benchmark. | It checks claims that already cite a URL, by word containment. receipts also finds a primary source for uncited sentences and checks an exact copied quote, not overlapping vocabulary. |

[비교 원문](docs/positioning.md)

## 한계

- 인용 일치는 그 말이 받은 페이지에 있다는 것까지만 증명합니다. 주장이 사실이라는 보장은 아닙니다.
- 문장 분리는 휴리스틱입니다. 특이한 문장부호, 중첩 인용, Markdown 때문에 문장 경계가 어긋날 수 있습니다. 잘못 나뉘면 인용문과 그 출처 링크가 다른 줄로 갈라져, 그 인용에는 `cited_quote_missing`이 붙지 않습니다. 에이전트가 붙인 영수증은 그대로 검증됩니다.
- 데이터베이스에서 직접 집계한 수치처럼 그 값을 적은 웹 문장이 없는 주장은 ⚠️로 남습니다. 인용할 문장이 없기 때문입니다.
- 인용문이 문장을 뒷받침하는지, 반박하는지는 모델이 판단합니다. 독자가 확인할 수 있도록 근거 옆에 표시합니다.
- JS 전용 페이지, 로그인 장벽, 스캔 PDF, 열 때 비밀번호가 필요한 PDF, pypdf가 없을 때의 PDF는 `fetch_failed`로 처리될 수 있습니다. 검증 가능한 다른 1차 출처를 확보하지 못하면 ⚠️로 남습니다.
- HTTP 200으로 온 로그인·유료 벽·봇 확인 화면은 길이가 아니라 신호로 알아봅니다. 짧은 페이지(보이는 글자 400자 미만)에 차단 문구가 있거나, 길이와 상관없이 마크업이 그렇다고 밝히거나(`isAccessibleForFree` false, 비밀번호 입력칸, 로그인·구독 경로로 끝난 리다이렉트), 유료 벽 클래스 이름과 차단 문구가 함께 있거나, 차단 문구가 2개 이상이면서 1000자당 1개 이상일 때입니다. 이때 인용이 없으면 `fetch_failed`(`blocked: …`)가 되어 문장은 `fake_receipt`가 아닌 ⚠️ `unverifiable_receipt`입니다. 이런 신호가 하나도 없는 벽(스크립트에는 전문을 주고 브라우저에서만 자르는 곳, 문구 목록에 없는 표현을 쓰는 곳)은 여전히 본문으로 읽힙니다. 문구 목록은 영어·한국어·일본어·중국어를 다룹니다.
- 페이지 인코딩은 브라우저와 같은 WHATWG 순서(BOM → HTTP charset → 앞 1024바이트의 `<meta>` → UTF-8)로 판별합니다. 규칙은 [docs/schema.md](docs/schema.md#how-verifypy-reads-a-fetched-page)에 있습니다.
- `fetch.py`는 봇 확인·로그인 화면처럼 보이는 짧은 페이지와 결과가 비어 있는 JSON에 `WARNING:`을 출력합니다. 휴리스틱이라 차단 페이지를 놓치거나 짧은 실제 페이지를 잘못 표시할 수 있습니다.
- SSRF 가드는 모든 단계에서 루프백·사설망·링크로컬(169.254.169.254 같은 클라우드 메타데이터)·예약 주소를 막고, IPv4-mapped·NAT64·6to4·Teredo 주소 안에 든 IPv4에도 같은 규칙을 씁니다. 직접 연결은 검사한 그 주소로 이어 DNS rebinding이 끼어들 수 없습니다. HTTP(S) 프록시를 쓰면 요청을 보내기 전에 목적지를 해석해 검사하지만, 프록시가 다시 해석하므로 주소를 고정할 수 없고, 프록시만 해석할 수 있는 이름은 검사 없이 넘어갑니다. `RECEIPTS_ALLOW_PRIVATE_HOSTS=1`로 끌 수 있습니다(사내 문서를 일부러 검사할 때).
- 화면 문구는 영어·한국어·일본어·중국어(간체)로 나옵니다. 그 밖의 언어(번체 중국어 포함)는 `lang="en"`을 단 영어 문구입니다. 페이지 언어는 한국어·일본어·중국어만 추정하므로 다른 언어 글에는 `language` 필드를 주세요. `verify.py`가 적는 세부 사유(`HTTP 403`, `blocked: …`)와 `--format md|json` 요약은 영어입니다.
- CI 워크플로(`.github/workflows/test.yml`)는 로컬에서만 확인했습니다. YAML을 읽어 구조를 보고, 커밋된 트리의 깨끗한 사본에서 Python 3.9·3.13, pypdf 있음·없음 네 경우를 새 가상환경으로 같은 명령 그대로 macOS에서 돌렸습니다(`act`·Docker 없음). GitHub Ubuntu 러너에서의 첫 실행은 push 뒤입니다.
- 판정은 실행 당일 받은 페이지를 기준으로 합니다. 이후 페이지가 바뀔 수 있습니다.

## 라이선스

[MIT](LICENSE)
