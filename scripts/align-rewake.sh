#!/bin/sh
# PostCompact(manual) + asyncRewake: exit 2 wakes the idle session with stderr.
# Only for a person at an interactive session: not -p/SDK runs, not subagents.
[ "${CLAUDE_CODE_ENTRYPOINT:-}" = cli ] || exit 0
case $(cat) in *'"agent_id"'*) exit 0 ;; esac
echo "手动 /compact 刚完成。现在直接输出对齐，不调用工具，不问问题：用你的话讲 mission、milestone 和各自核心结论、当前目标、要处理的问题、做事顺序；一屏内；范围写明管什么不管什么，顺序写明为什么先做第一项；没读回的状态标“未核”。" >&2
exit 2
