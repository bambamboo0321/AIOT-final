#!/usr/bin/env bash
# SmartIntake team status — 一次看到三人的狀態與 repo 動態（只讀取，不修改任何東西）
# 用法：scripts/team-status.sh [天數門檻，預設 2]
set -u

STALE_DAYS="${1:-2}"
MEMBERS="pi pi-an pi-57"
REMOTE="origin"
MAIN="$REMOTE/main"

cd "$(git rev-parse --show-toplevel 2>/dev/null)" || { echo "請在 AIOT-final repo 裡執行"; exit 1; }

if [ -t 1 ]; then B=$'\e[1m'; Y=$'\e[33m'; R=$'\e[31m'; G=$'\e[32m'; D=$'\e[2m'; N=$'\e[0m'; else B=; Y=; R=; G=; D=; N=; fi
now=$(date +%s)

echo "${B}== 取得最新內容 ==${N}"
if git fetch --prune "$REMOTE" 2>/dev/null; then
  echo "${G}fetch OK${N}"
else
  echo "${Y}fetch 失敗，以下是本機已知的舊資料${N}"
fi

echo
echo "${B}== 狀態檔（$MAIN:docs/status/）==${N}"
for m in $MEMBERS; do
  f="docs/status/$m.md"
  echo
  if ! git cat-file -e "$MAIN:$f" 2>/dev/null; then
    echo "${R}[$m] 沒有狀態檔 $f${N}"
    continue
  fi
  ts=$(git log -1 --format=%ct "$MAIN" -- "$f")
  rel=$(git log -1 --format=%cr "$MAIN" -- "$f")
  age=$(( (now - ts) / 86400 ))
  if [ "$age" -ge "$STALE_DAYS" ]; then
    echo "${B}[$m]${N} ${R}最後更新 $rel（超過 $STALE_DAYS 天）${N}"
  else
    echo "${B}[$m]${N} ${D}最後更新 $rel${N}"
  fi
  git show "$MAIN:$f" | sed 's/^/  /'
done

echo
echo "${B}== 各 branch 最新動態 ==${N}"
git for-each-ref --sort=-committerdate "refs/remotes/$REMOTE/" \
  --format='%(refname:short)|%(committerdate:relative)|%(authorname)|%(subject)' |
while IFS='|' read -r ref when who subj; do
  [ "$ref" = "$REMOTE/HEAD" ] && continue
  [ "$ref" = "$REMOTE" ] && continue
  ahead=""
  if [ "$ref" != "$MAIN" ]; then
    n=$(git rev-list --count "$MAIN..$ref" 2>/dev/null || echo "?")
    ahead=" ${D}(比 main 多 $n 個 commit)${N}"
  fi
  printf '  %-42s %-16s %-14s %s%s\n' "$ref" "$when" "$who" "$subj" "$ahead"
done

echo
echo "${B}== $MAIN 上、你目前 branch（$(git rev-parse --abbrev-ref HEAD)）還沒有的變更 ==${N}"
new=$(git rev-list --count "HEAD..$MAIN" 2>/dev/null || echo 0)
if [ "$new" = "0" ]; then
  echo "  ${G}沒有，已是最新${N}"
else
  git log --format='  %h %cr %an: %s' "HEAD..$MAIN"
  shared=$(git diff --name-only "HEAD...$MAIN" -- contracts/ database/ docs/plans/ 2>/dev/null)
  if [ -n "$shared" ]; then
    echo
    echo "  ${R}${B}注意：共用規格有變動${N}"
    echo "$shared" | sed 's/^/    /'
  fi
  echo
  echo "  ${D}在 main 上更新：git pull --rebase；在 feature branch 上：git rebase $MAIN 或 git merge $MAIN${N}"
fi
