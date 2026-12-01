#!/bin/bash
# check-python.sh
# PostToolUse hook: formats and lints an edited Python file, then runs the test suite.
# Exit code 2 sends stderr back to Claude so it can fix the problem.

INPUT=$(cat)
FILE_PATH=$(echo "$INPUT" | jq -r '.tool_input.file_path // empty')

# Only act on Python files
case "$FILE_PATH" in
  *.py) ;;
  *) exit 0 ;;
esac

RUFF="$CLAUDE_PROJECT_DIR/.venv/bin/ruff"
PYTEST="$CLAUDE_PROJECT_DIR/.venv/bin/pytest"

# Skip quietly until the tools are installed in the virtual environment
if [ ! -x "$RUFF" ]; then
  exit 0
fi

"$RUFF" format "$FILE_PATH" >/dev/null 2>&1

LINT_OUTPUT=$("$RUFF" check --fix "$FILE_PATH" 2>&1)
LINT_RC=$?
if [ $LINT_RC -ne 0 ]; then
  echo "Lint errors in $FILE_PATH:" >&2
  echo "$LINT_OUTPUT" >&2
  exit 2
fi

if [ -x "$PYTEST" ] && [ -d "$CLAUDE_PROJECT_DIR/tests" ]; then
  TEST_OUTPUT=$(cd "$CLAUDE_PROJECT_DIR" && "$PYTEST" -x -q 2>&1)
  TEST_RC=$?
  # pytest exit code 5 means "no tests collected", which is fine early on
  if [ $TEST_RC -ne 0 ] && [ $TEST_RC -ne 5 ]; then
    echo "Tests failed after editing $FILE_PATH:" >&2
    echo "$TEST_OUTPUT" | tail -n 30 >&2
    exit 2
  fi
fi

exit 0
