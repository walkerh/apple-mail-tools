#!/usr/bin/env bash
set -euo pipefail

commit_file="$1"

# Read subject line (skip comment lines for -m commits)
subject=$(grep -v '^#' "$commit_file" | head -1)
subject_len=${#subject}

if (( subject_len > 50 )); then
    echo "error: commit subject too long ($subject_len > 50 chars)"
    echo "  $subject"
    exit 1
fi

# Check body lines (line 3 onward, skipping subject and blank separator)
line_num=0
while IFS= read -r line || [[ -n "$line" ]]; do
    line_num=$((line_num + 1))
    [[ "$line" =~ ^# ]] && continue  # skip git comment lines
    (( line_num <= 2 )) && continue  # skip subject and blank separator
    len=${#line}
    if (( len > 72 )); then
        echo "error: commit body line $line_num too long ($len > 72 chars)"
        echo "  $line"
        exit 1
    fi
done < "$commit_file"

exit 0
