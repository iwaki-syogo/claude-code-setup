#!/bin/bash
# Save a screenshot of just the Chrome browser window (not full screen).
# Usage: save-browser-screenshot.sh <output_path> [url_pattern]
#
# WHY THIS EXISTS:
#   screencapture -x captures the entire screen (VS Code + browser).
#   screencapture -R <bounds> captures a region but includes overlapping windows.
#   This script uses screencapture -l <CGWindowID> to capture ONLY the Chrome
#   window, regardless of what's in front on screen.
#
# url_pattern: optional substring to match tab URL.
#   When provided, the matching tab is activated before capture.

OUTPUT="$1"
URL_PATTERN="$2"

if [ -z "$OUTPUT" ]; then
    echo "Usage: $0 <output_path.png> [url_pattern]" >&2
    exit 1
fi

# Activate Chrome and optionally select tab matching url_pattern
if [ -n "$URL_PATTERN" ]; then
    osascript -e "
tell application \"Google Chrome\"
  set found to false
  repeat with w in windows
    if found then exit repeat
    set tabIdx to 1
    repeat with t in tabs of w
      if URL of t contains \"$URL_PATTERN\" then
        set active tab index of w to tabIdx
        set index of w to 1
        set found to true
        exit repeat
      end if
      set tabIdx to tabIdx + 1
    end repeat
  end repeat
  activate
end tell" 2>/dev/null
else
    osascript -e 'tell application "Google Chrome" to activate' 2>/dev/null
fi

sleep 0.8

# Get Chrome's CGWindowID via Swift (CGWindowID != AppleScript window ID).
# Pick the LARGEST on-screen layer-0 window: the first match can be a zero-size
# or off-screen shell, and `screencapture -l` then fails ("could not create
# image from window") — which used to be reported as success. See below.
SWIFT_ERR="$(mktemp -t sbs-swifterr)"
WINDOW_ID=$(swift -e '
import Cocoa
let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as! [[String: Any]]
var best: (id: Int, area: Double) = (0, 0)
for w in list {
  guard (w["kCGWindowOwnerName"] as? String) == "Google Chrome",
        (w["kCGWindowLayer"] as? Int) == 0,
        let id = w["kCGWindowNumber"] as? Int,
        let b = w["kCGWindowBounds"] as? [String: Any],
        let width = b["Width"] as? Double,
        let height = b["Height"] as? Double else { continue }
  let area = width * height
  if area > best.area { best = (id, area) }
}
if best.area > 0 { print(best.id) }
' 2>"$SWIFT_ERR")
SWIFT_STATUS=$?

# ---------------------------------------------------------------------------
# A FALSE DIAGNOSIS is as expensive as a false success. When the Swift
# toolchain itself refuses to run, the probe prints nothing, and answering
# "Chrome may be closed" would send the reader to look at a window that is on
# screen the whole time. A typical cause: a macOS major update resets the Xcode
# licence and `swift -e` dies with "You have not agreed to the Xcode license
# agreements". Say what actually failed, in the failing tool's own words.
# ---------------------------------------------------------------------------
if [ -z "$WINDOW_ID" ]; then
    echo "ERROR: Could not get a capturable Chrome CGWindowID." >&2
    if [ "$SWIFT_STATUS" -ne 0 ] || [ -s "$SWIFT_ERR" ]; then
        echo "  The swift probe failed (exit $SWIFT_STATUS). Its own words:" >&2
        sed 's/^/    /' "$SWIFT_ERR" >&2
        echo "  → A toolchain problem, NOT a window problem and NOT Screen Recording." >&2
        echo "    After a macOS update the Xcode licence is the usual cause:" >&2
        echo "      sudo xcodebuild -license accept   (needs a real terminal for the password)" >&2
    else
        echo "  Chrome may be closed, minimised, or have only zero-size windows." >&2
    fi
    rm -f "$SWIFT_ERR"
    exit 1
fi
rm -f "$SWIFT_ERR"

echo "Chrome CGWindowID: $WINDOW_ID"

# ---------------------------------------------------------------------------
# Verify the capture actually produced a file. `screencapture -l` can print
# "could not create image from window" and still exit 0, leaving either no file
# or a 0-byte one. Reporting "Saved" in that case is a FALSE SUCCESS: the caller
# believes it holds evidence it does not have. Fail loudly instead, and never
# leave an empty file behind for someone to mistake for a screenshot.
# ---------------------------------------------------------------------------
screencapture -l "$WINDOW_ID" "$OUTPUT"
CAPTURE_STATUS=$?

diagnose_failure() {
    echo "  Diagnosing..." >&2
    local probe
    probe="$(mktemp -t sbs-probe).png"
    rm -f "$probe"
    # A 10x10 px region probe captures nothing meaningful but proves whether
    # screencapture works AT ALL. If even this fails, it is a permission
    # problem, not a window-selection problem.
    if screencapture -x -R 0,0,10,10 "$probe" >/dev/null 2>&1 && [ -s "$probe" ]; then
        rm -f "$probe"
        echo "  screencapture works for regions but NOT for this window." >&2
        echo "  → The Chrome window is likely minimised or on another Space." >&2
        echo "    Bring it to the current Space and retry." >&2
    else
        rm -f "$probe"
        echo "  screencapture cannot capture ANYTHING → Screen Recording is not granted." >&2
        echo "  → Grant it to the app hosting this shell, then RESTART that app:" >&2
        echo "    System Settings → Privacy & Security → Screen Recording" >&2
        echo "    (for a Claude Code session, macOS holds ClaudeCode.app responsible —" >&2
        echo "     ~/.local/share/claude/ClaudeCode.app — not the terminal (iTerm2 /" >&2
        echo "     Terminal.app); add it with + then Cmd+Shift+G and the path)" >&2
        echo "  Until then this script cannot produce evidence — do not treat a" >&2
        echo "  missing screenshot as 'the page looked fine'." >&2
    fi
}

if [ "$CAPTURE_STATUS" -ne 0 ]; then
    rm -f "$OUTPUT"
    echo "ERROR: screencapture failed (exit $CAPTURE_STATUS). No file written." >&2
    diagnose_failure
    exit 1
fi

if [ ! -s "$OUTPUT" ]; then
    rm -f "$OUTPUT"
    echo "ERROR: screencapture produced no image (empty or missing file)." >&2
    diagnose_failure
    exit 1
fi

# Confirm it really is a PNG (magic bytes), not a truncated/garbage file.
if ! head -c 8 "$OUTPUT" | od -An -tx1 | tr -d ' \n' | grep -qi '^89504e470d0a1a0a$'; then
    echo "ERROR: $OUTPUT is not a valid PNG. Leaving it for inspection." >&2
    exit 1
fi

BYTES=$(wc -c < "$OUTPUT" | tr -d ' ')
echo "Saved browser screenshot to $OUTPUT (${BYTES} bytes)"
