#!/bin/zsh
# P8（第八轮正文）：确认闸 + 旧四场景 + 两代备份。只用仓内片段，不碰真实 ~/.zcode。
set -u
T=$(mktemp -d /tmp/sdd_p8.XXXXXX)
REPO=/Users/xiaotiac/Documents/GitHub/shenbi
R="$T/repo"; mkdir -p "$R/docs/superpowers/agents"
cp "$REPO"/docs/superpowers/agents/*.md "$R/docs/superpowers/agents/"
awk '/^   : "\$\{SEAT_INSTALL_CONFIRMED/{f=1} f&&/^   done$/{print; exit} f' "$REPO/docs/superpowers/sdd-next.md" | sed 's/^   //' > "$T/install.sh"
awk '/^   git status --porcelain -- docs\/superpowers\/agents/{f=1} f&&/^   done$/{print; exit} f' "$REPO/docs/superpowers/sdd-next.md" | sed 's/^   //' > "$T/compare.sh"
echo "抽出片段行数: install=$(wc -l < "$T/install.sh" | tr -d ' ') compare=$(wc -l < "$T/compare.sh" | tr -d ' ')；首行: $(head -1 "$T/install.sh" | cut -c1-60)"
cd "$R" || exit 9
inst() { ( SEAT_INSTALL_CONFIRMED=1 HOME="$1" zsh "$T/install.sh" ) 2>&1 | tail -2; }
cmp8() { local h="$1" n=0; for f in docs/superpowers/agents/*.md; do cmp -s "$f" "$h/.zcode/agents/$(basename "$f")" && n=$((n+1)); done; echo "$n/8 cmp"; }
sha() { cat "$1"/.zcode/agents/*.md | shasum -a 256 | cut -c1-16; }

echo "== ⓪ 确认闸：SEAT_INSTALL_CONFIRMED 未设 → 中止、零覆盖"
H0="$T/h0"; mkdir -p "$H0/.zcode/agents"; cp docs/superpowers/agents/*.md "$H0/.zcode/agents/"
sed -i '' 's#^model:.*#model: local/pin#' "$H0/.zcode/agents/scout.md"
B=$(sha "$H0"); ( HOME="$H0" zsh "$T/install.sh" ); echo "rc=$?"; A=$(sha "$H0")
echo "安装件前后 sha: $B → $A（应相同）；备份目录数: $(ls -d "$H0"/.zcode/agents.bak-* 2>/dev/null | wc -l | tr -d ' ')；scout model: $(grep '^model:' "$H0/.zcode/agents/scout.md")"
echo "bash 非交互下同一条: "; ( HOME="$H0" bash "$T/install.sh" ); echo "rc=$?"

echo "== ① 本地只改过 model: 行"
H1="$T/h1"; mkdir -p "$H1/.zcode/agents"; cp docs/superpowers/agents/*.md "$H1/.zcode/agents/"
sed -i '' 's#^model:.*#model: zz/local-pin#' "$H1/.zcode/agents/scout.md"
echo "compare: $(HOME="$H1" zsh "$T/compare.sh" | tr '\n' ' ')"
inst "$H1" >/dev/null; grep '^model:' "$H1/.zcode/agents/scout.md"; cmp8 "$H1"

echo "== ② 全新机器"
H2="$T/h2"; mkdir -p "$H2"
echo "compare: $(HOME="$H2" zsh "$T/compare.sh" | sort | uniq -c | tr '\n' ' ')"
inst "$H2" | tail -1; echo "备份目录文件数: $(find "$H2"/.zcode/agents.bak-* -maxdepth 1 -type f | wc -l | tr -d ' ')"; cmp8 "$H2"

echo "== ③ 正本无 model: 行而本地有 pin"
H3="$T/h3"; mkdir -p "$H3/.zcode/agents"; cp docs/superpowers/agents/*.md "$H3/.zcode/agents/"
sed -i '' '/^name:/a\
model: c5c002b4-a273-46fe-91ad-fd52c2af4e55/deepseek-v4-flash
' "$H3/.zcode/agents/sdd-verifier.md"
echo "compare: $(HOME="$H3" zsh "$T/compare.sh" | tr '\n' ' ')"
inst "$H3" >/dev/null; echo "verifier 第 1–4 行: $(sed -n '1,4p' "$H3/.zcode/agents/sdd-verifier.md" | tr '\n' '|')"; cmp8 "$H3" | sed 's/^/（③ 保留本机 pin，故与正本差一行属预期）/'

echo "== ④ 备份失败即中止"
H4="$T/h4"; mkdir -p "$H4/.zcode/agents"; cp docs/superpowers/agents/*.md "$H4/.zcode/agents/"
B=$(sha "$H4"); ( cp() { return 1; }; SEAT_INSTALL_CONFIRMED=1 HOME="$H4" source "$T/install.sh" ); echo "rc=$?"; A=$(sha "$H4")
echo "安装件前后 sha: $B → $A（应相同）"

echo "== ⑤ 同一 HOME 连跑两次（两次之间改的是本地 pin，不是正本）"
H5="$T/h5"; mkdir -p "$H5/.zcode/agents"; cp docs/superpowers/agents/*.md "$H5/.zcode/agents/"
sed -i '' 's#^model:.*#model: gen1/gen1#' "$H5/.zcode/agents/scout.md"
inst "$H5" >/dev/null
sed -i '' 's#^model:.*#model: gen2/gen2#' "$H5/.zcode/agents/scout.md"
sleep 1
inst "$H5" >/dev/null
echo "$(ls -d "$H5"/.zcode/agents.bak-* | wc -l | tr -d ' ') 个备份目录"
for d in "$H5"/.zcode/agents.bak-*; do echo "$(basename $d): scout model = $(grep '^model:' $d/scout.md)"; done
echo "当前安装件 scout model = $(grep '^model:' $H5/.zcode/agents/scout.md)"
echo "正本 scout 的 model: 行: $(grep '^model:' docs/superpowers/agents/scout.md)"
rm -rf "$T"
