#!/bin/bash
# protect-files.sh
# PreToolUse hook: blocks Edit/Write calls that target protected paths.
# Exit code 2 blocks the call and sends stderr back to Claude as feedback.

INPUT=$(cat)
FILE_PATH=$(echo "$INPUT" | jq -r '.tool_input.file_path // empty')

# Normalize Windows backslash separators so the patterns below match
FILE_PATH="${FILE_PATH//\\//}"

# The example env file is meant to be edited and committed
case "$FILE_PATH" in
  *.env.example) exit 0 ;;
esac

PROTECTED_PATTERNS=(".env" ".git/" "data/real/" "secrets/")

for pattern in "${PROTECTED_PATTERNS[@]}"; do
  if [[ "$FILE_PATH" == *"$pattern"* ]]; then
    echo "Blocked: $FILE_PATH matches protected pattern '$pattern'. Use synthetic data only." >&2
    exit 2
  fi
done

exit 0
