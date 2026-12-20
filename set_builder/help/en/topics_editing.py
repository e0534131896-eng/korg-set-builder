"""English Help topics: Editing, copy/move/D&D, collisions, renaming, properties, and STS."""

from __future__ import annotations

from typing import Dict, List

TOPICS_EDITING: List[Dict[str, object]] = [
    {
        "id": "copy_move_dnd",
        "category": "Editing & Organizing",
        "title": "Copy, Move & Drag-and-Drop",
        "keywords": ["copy", "paste", "cut", "move", "drag", "drop", "multi-select", "fill_free", "keep_pos", "duplicate"],
        "body": """
<h1>Copy, Move &amp; Drag-and-Drop</h1>
<p>
  All organizing actions work uniformly across <b>Styles</b>, <b>Performances</b>, and <b>Pads</b>.
</p>

<h2>Copying a Single Item from a Source Tab</h2>
<ol>
  <li>Open a source set tab and click the desired slot.</li>
  <li>In the Properties panel, pick the target bank and page in the <b>Final Set</b> (including custom Favorite bank names if set).</li>
  <li>Click <b>+ Add to Final Set</b>. If the chosen slot is occupied, the button is disabled with an explanation — choose a free slot.</li>
</ol>

<h2>Multi-Select &amp; Batch Copy</h2>
<p>
  Click <b>Multi-Select</b> (or hold <code>Ctrl</code> and click slots) to select multiple items at once.
  When copying a group, choose between two placement modes:
</p>
<ul>
  <li><b>Fill free slots (from this page onward)</b> (<code>fill_free</code>): Places items into consecutive free slots starting at the selected page.</li>
  <li><b>Keep relative page position (block collisions)</b> (<code>keep_pos</code>): Preserves each item's slot offset and blocks the copy if any target slot is occupied.</li>
</ul>
<p>Then click <b>Copy selected to target</b>.</p>

<h2>Drag &amp; Drop in the Final Set</h2>
<ul>
  <li>Drag a single slot, a multi-selection, a whole page, or an entire bank to a target location.</li>
  <li><b>Hover bank/page switch:</b> While dragging, hover ~<code>450ms</code> over a bank or page button to switch to it automatically and drop there.</li>
  <li>Dropping one slot onto an occupied slot swaps their positions.</li>
</ul>

<h2>Keyboard Copy, Cut &amp; Paste</h2>
<ul>
  <li><code>Ctrl+C</code> — Copy selected item(s) (from a source tab or the Final Set).</li>
  <li><code>Ctrl+X</code> — Cut from the Final Set (not available on source tabs).</li>
  <li><code>Ctrl+V</code> — Paste at the active slot in the Final Set.</li>
</ul>

<h2><b>Move to...</b> Dialog</h2>
<p>
  For any item in the Final Set, click <b>Move to...</b> in the Properties panel to pick an exact target bank, page, and slot cleanly.
</p>
""",
    },
    {
        "id": "collisions",
        "category": "Editing & Organizing",
        "title": "Handling Collisions & Auto-Relocation",
        "keywords": ["collision", "collisions", "relocate", "auto", "settings", "replace", "swap", "free", "cancel"],
        "body": """
<h1>Handling Collisions &amp; Auto-Relocation</h1>

<h2>Target Slot Collision Dialog</h2>
<p>
  When pasting or moving onto occupied slots, the <b>Target Slot Collision</b> dialog offers 3 choices:
</p>
<ul>
  <li><b>Replace:</b> Overwrites or swaps the existing item(s) at the target.</li>
  <li><b>Fill Free Slots:</b> Leaves existing items untouched and places new ones only into empty slots.</li>
  <li><b>Cancel:</b> Aborts the operation with no changes.</li>
</ul>

<h2>Auto-Relocation in <b>Settings</b></h2>
<p>Open <b>Settings</b> in the top bar to toggle:</p>
<ul>
  <li><b>Auto-relocate colliding Performances to free slots</b> — helpful when merging sets whose Performances share slot numbers.</li>
  <li><b>Auto-relocate colliding Pads to free slots</b> — prevents overlapping Pads from different sets by moving colliding ones to free slots automatically.</li>
</ul>

<h2>Collision Indicator in the Top Bar</h2>
<p>
  Right under the RAM bar sits a collision status button. When active collisions exist, click it to list and jump straight to each one before building.
</p>
""",
    },
    {
        "id": "renaming_deleting",
        "category": "Editing & Organizing",
        "title": "Renaming, Deleting & Favorite Bank Names",
        "keywords": ["rename", "delete", "remove", "clear page", "favorite", "bank", "setup.gbl"],
        "body": """
<h1>Renaming, Deleting &amp; Favorite Bank Names</h1>

<h2>Renaming an Item in the Final Set</h2>
<ol>
  <li>Select a Style, Performance, or Pad in the <b>Final Set</b> tab.</li>
  <li>Edit the name field in the Properties panel and click <b>Rename</b>.</li>
</ol>
<p>Renames apply only to the exported <code>.SET</code> and never modify the source set.</p>

<h2>Removing an Item, Page, or Bank</h2>
<ul>
  <li><b>Remove from Final Set:</b> Removes only the selected item.</li>
  <li><b>Clear Page:</b> Removes all items on the active page of the current bank.</li>
  <li><b>Clear Bank:</b> Removes all items in the selected bank.</li>
</ul>

<div class="callout note">
  <b>Note:</b> Removing items only edits your Final Set plan — source files on disk are never deleted.
</div>

<h2>12 Favorite Style Bank Names</h2>
<p>
  On the Korg Pa600, the 12 Favorite Style bank names are stored in <code>GLOBAL/SETUP.GBL</code>.
  The app lets you:
</p>
<ul>
  <li>Automatically read bank names from source sets and display them in target dropdowns and the Move dialog.</li>
  <li>Rename Favorite banks in the Final Set and persist them when exporting the <code>.SET</code>.</li>
  <li>Moving, swapping, or copying a whole Favorite bank updates its custom name accordingly.</li>
</ul>
""",
    },
    {
        "id": "properties_panel",
        "category": "Editing & Organizing",
        "title": "Properties Panel, Tempo & Pad Volume",
        "keywords": ["properties", "tempo", "bpm", "speed", "volume", "pad", "reset", "size", "ram"],
        "body": """
<h1>Properties Panel, Tempo &amp; Pad Volume</h1>
<p>
  The Properties panel displays all details and editing controls for the currently selected item (or multi-selection).
</p>

<h2>Editing Style Tempo</h2>
<ul>
  <li>Adjust style tempo between <code>30–250 BPM</code>.</li>
  <li>The panel shows the original source tempo, and <b>Reset</b> restores it at any time.</li>
  <li><b>Batch edit:</b> With multi-selection (or at page/bank scope), apply one uniform tempo to all selected styles together.</li>
</ul>

<h2>Pad Volume Scaling</h2>
<ul>
  <li>For Pads, a relative volume slider lets you scale loudness between <code>0%–200%</code>.</li>
  <li><code>100%</code> is the original pad volume. Click <b>Reset</b> to return to <code>100%</code>.</li>
</ul>

<h2>RAM Breakdown</h2>
<p>
  For styles, the panel separates raw accompaniment size from total size (Style + STS), helping you spot exactly what uses the most memory.
</p>
""",
    },
    {
        "id": "sts_editing",
        "category": "Editing & Organizing",
        "title": "STS Editing & Performance Override",
        "keywords": ["sts", "sts1", "sts2", "sts3", "sts4", "performance", "perfv1.0", "override", "replace", "reset", "toggle"],
        "body": """
<h1>STS Editing &amp; Performance Override</h1>
<p>
  Every Style includes up to four Single Touch Settings (<code>STS1–4</code>).
  You can control them individually or in bulk to save RAM and tailor sounds for live play.
</p>

<h2>Enabling &amp; Disabling STS1–4</h2>
<ul>
  <li>Toggle any of <code>STS1–4</code> directly on a single style.</li>
  <li>With multi-selection (or page/bank scope), click <b>Apply STS mask</b> to update all selected styles at once.</li>
  <li>Disabling an STS drops its sample dependencies from RAM — an effective way to free memory without deleting the style.</li>
</ul>

<h2>Replacing an STS from a Performance</h2>
<ol>
  <li>Select a style and click <b>Choose from Performances...</b> inside the STS card.</li>
  <li>Browse banks or search Performances by name in the picker dialog.</li>
  <li>Double-click or confirm your choice — or click <b>Restore style default</b> / <b>Reset</b> to revert.</li>
</ol>

<div class="callout warn">
  <b>Compatibility limit:</b>
  STS Performance override is only supported on Korg Pa600 <code>PerfV1.0</code> styles. Older style formats disable this button with an explanation.
</div>
""",
    },
]
