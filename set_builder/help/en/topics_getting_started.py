"""English Help topics: Getting started, hardware limits, projects, and organ preview."""

from __future__ import annotations

from typing import Dict, List

TOPICS_GETTING_STARTED: List[Dict[str, object]] = [
    {
        "id": "welcome",
        "category": "Getting Started",
        "title": "Welcome & Quick Start",
        "keywords": ["intro", "start", "guide", "overview", "about", "workflow", "backup"],
        "body": """
<h1>Welcome to Korg Pa600 Set Builder</h1>
<p class="lead">
  A desktop tool for inspecting, editing, planning, and merging <code>.SET</code> folders for the
  <b>Korg Pa600</b> arranger keyboard — with full dependency tracking, collision prevention,
  automatic PCM deduplication, and built-in hardware limit enforcement.
</p>

<div class="callout warn">
  <b>Important — back up your keyboard first:</b>
  Before loading any new or merged set onto your Korg Pa600, always create a full USB backup of your keyboard.
  This app never modifies your source folders; it always exports a separate new <code>.SET</code> folder.
</div>

<h2>Recommended 5-Step Workflow</h2>
<ol>
  <li><b>Load source sets:</b> Click <b>Add Set (.SET)</b> in the top bar and select one or more <code>.SET</code> folders. Each set opens in its own tab modeled after the keyboard LCD.</li>
  <li><b>Build your "Final Set":</b> Switch to a source tab, select a Style, Performance, or Pad (or toggle <b>Multi-Select</b>), and click <b>+ Add to Final Set</b> — or use <code>Ctrl+C</code> / <code>Ctrl+V</code>.</li>
  <li><b>Organize &amp; customize:</b> In the <b>Final Set</b> tab you can drag and drop slots, rename items and Favorite bank names, adjust <b>Tempo</b>, scale <b>Pad</b> volume, and toggle or override <b>STS1–4</b>.</li>
  <li><b>Check RAM &amp; collisions:</b> Watch the top PCM RAM bar (up to <code>96.00 MiB</code>) and the collision indicator right next to it.</li>
  <li><b>Build &amp; verify:</b> Click <b>Build &amp; Verify Set</b>, choose a destination folder, and wait for the build and verification report. Copy the output folder to a USB drive and load it on the keyboard.</li>
</ol>

<div class="callout tip">
  <b>Tip:</b> Press <code>F1</code> at any time to open Help. Inside certain dialogs (like the set browser or Performance picker), <code>F1</code> opens the relevant topic directly.
</div>

<h2>Useful Links</h2>
<ul>
  <li><a href="help://hardware_limits">Korg Pa600 Hardware Limits</a></li>
  <li><a href="help://projects_sets">Managing Sets &amp; Projects</a></li>
  <li><a href="help://copy_move_dnd">Copy, Move &amp; Drag-and-Drop</a></li>
  <li><a href="help://shortcuts">Keyboard Shortcuts</a></li>
</ul>
""",
    },
    {
        "id": "hardware_limits",
        "category": "Getting Started",
        "title": "Korg Pa600 Hardware Limits",
        "keywords": ["limits", "hardware", "memory", "ram", "pcm", "96", "mib", "256", "128", "600", "320"],
        "body": """
<h1>Korg Pa600 Hardware Limits</h1>
<p>
  The app tracks and enforces all official Korg Pa600 hardware limits in real time so you catch issues before loading a set on the keyboard.
</p>

<table>
  <tr>
    <th>Component</th>
    <th>Max Limit</th>
    <th>File / Bank Layout in <code>.SET</code></th>
  </tr>
  <tr>
    <td><b>User PCM RAM</b></td>
    <td><code>96.00 MiB</code></td>
    <td>Up to <code>99</code> <code>PCM/RAM*.PCM</code> files</td>
  </tr>
  <tr>
    <td><b>User Sounds</b></td>
    <td><code>256</code></td>
    <td><code>USER01.PCG + USER02.PCG</code></td>
  </tr>
  <tr>
    <td><b>User DrumKits</b></td>
    <td><code>128</code></td>
    <td><code>USERDK.PCG</code></td>
  </tr>
  <tr>
    <td><b>Styles</b></td>
    <td><code>600</code></td>
    <td><code>FAVORITE01..12.STY + USER01..03.STY</code> (40 per bank)</td>
  </tr>
  <tr>
    <td><b>Performances</b></td>
    <td><code>320</code></td>
    <td><code>BANK01..08.PRF</code> (40 per bank)</td>
  </tr>
  <tr>
    <td><b>Pads</b></td>
    <td><code>320</code></td>
    <td><code>USER01..10.PAD</code> (32 per bank)</td>
  </tr>
</table>

<h2>RAM Bar in the Top Header</h2>
<ul>
  <li><b>Green:</b> Safe and healthy memory usage.</li>
  <li><b>Amber:</b> Approaching the <code>96.00 MiB</code> limit — check before adding more heavy styles.</li>
  <li><b>Red:</b> Over the limit! Remove heavy items or disable unused <b>STS</b> slots before building.</li>
</ul>

<div class="callout tip">
  <b>Saving RAM:</b> The app automatically <i>deduplicates</i> identical PCM audio samples — if two styles share the exact same sample, it is loaded only once.
  You can also turn off unused STS slots in the Properties panel to reclaim even more RAM.
</div>
""",
    },
    {
        "id": "projects_sets",
        "category": "Getting Started",
        "title": "Managing Sets & Projects",
        "keywords": ["project", "add set", "base set", "save", "load", "browser", "recovery", "crash", "autosave", "korgproj"],
        "body": """
<h1>Managing Sets &amp; Projects</h1>

<h2>Adding Sets (<code>Add Set (.SET)</code>)</h2>
<p>
  Clicking <b>Add Set (.SET)</b> opens the <b>unified set browser</b>, allowing you to:
</p>
<ul>
  <li>Navigate quickly with <b>Up Folder</b>, typing a path and clicking <b>Go</b>, or using the sidebar shortcuts.</li>
  <li>Select a single <code>.SET</code> folder or multiple sets at once for import.</li>
  <li>Click <b>Select all sets here</b> to quickly load every <code>.SET</code> folder in the current directory.</li>
</ul>
<p>
  Sets load in the background with a progress bar so the UI stays responsive even for large libraries.
  Loaded sets are also listed in the bottom status bar.
</p>

<h2>Setting a Base Set</h2>
<p>
  When viewing a source set tab, click <b>Set as Base Set</b> to copy all Styles, Performances, and Pads from that set into the <b>Final Set</b> — ideal when starting from an existing set and tweaking it.
</p>

<h2>Saving &amp; Loading Projects (<code>.korgproj</code>)</h2>
<ul>
  <li><b>Save Project:</b> Saves your entire workspace — loaded set paths, Final Set selections and slots, renames, Favorite bank names, Tempo overrides, Pad volumes, and STS preferences — to a <code>.korgproj</code> file.</li>
  <li><b>Load Project:</b> Restores the saved workspace state.</li>
  <li>An asterisk <code>*</code> appears in the window title when there are unsaved changes, and you will be prompted before exiting.</li>
</ul>

<div class="callout note">
  <b>Automatic Crash Recovery:</b>
  The app silently writes a recovery snapshot (<code>autosave_recovery.korgproj</code>) after edits.
  If the app closes unexpectedly, the next launch prompts you to <b>Restore Work</b> or <b>Discard &amp; Start Fresh</b>.
  Explicitly saving the project clears the recovery snapshot.
</div>
""",
    },
    {
        "id": "organ_preview",
        "category": "Getting Started",
        "title": "Keyboard Preview & Navigation",
        "keywords": ["preview", "organ", "lcd", "screen", "tab", "tabs", "bank", "page", "slot", "sts", "dot", "purple", "red"],
        "body": """
<h1>Keyboard Preview &amp; Navigation</h1>
<p>
  The main view is modeled after the Korg Pa600 LCD screen, so banks, pages, and slot positions match what you see on the keyboard itself.
</p>

<h2>Top Tabs</h2>
<ul>
  <li><b>Final Set:</b> Always pinned as the primary tab, showing what will be built and exported into your new <code>.SET</code>.</li>
  <li><b>Source Set tabs:</b> Each imported <code>.SET</code> folder gets its own tab for browsing, searching, and picking items to copy.</li>
</ul>

<h2>Switching Item Type, Bank &amp; Page</h2>
<ul>
  <li>Use the type tabs to switch uniformly between <b>Styles</b>, <b>Performances</b>, and <b>Pads</b>.</li>
  <li>Pick a bank on the side (e.g. <code>FAVORITE01</code>–<code>FAVORITE12</code>, <code>USER01</code>–<code>USER03</code>) and flip pages (<code>P1</code>, <code>P2</code>...).</li>
  <li>Each slot displays its number (<code>01</code>–<code>08</code>), item name, and status dots.</li>
</ul>

<h2><code>STS1–4</code> Bar &amp; Status Dots</h2>
<p>Below the LCD sits the <code>STS1</code>–<code>STS4</code> bar (left-to-right, matching the physical keyboard):</p>
<ul>
  <li>Click any STS button directly to toggle or inspect that slot's STS state.</li>
  <li><b>Red/pink dot (<code>#F43F5E</code>):</b> All STS slots disabled (<code>0/4</code>).</li>
  <li><b>Purple dot (<code>#A855F7</code>):</b> Custom STS selection (some STS slots disabled or overridden).</li>
</ul>

<div class="callout tip">
  <b>Tooltip:</b> Hover over any slot or STS dot to inspect detailed status and source information.
</div>
""",
    },
]
