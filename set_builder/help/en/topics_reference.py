"""English Help topics: Search, Build/Export, Keyboard Shortcuts, and FAQ."""

from __future__ import annotations

from typing import Dict, List

TOPICS_REFERENCE: List[Dict[str, object]] = [
    {
        "id": "search",
        "category": "Search, Build & Export",
        "title": "Global & Local Search",
        "keywords": ["search", "find", "ctrl+f", "filter", "results", "scope", "all sets", "tab"],
        "body": """
<h1>Global &amp; Local Search</h1>
<p>
  Use the quick search bar in the corner of the tab strip to find Styles, Performances, and Pads instantly.
</p>

<h2>How to Search</h2>
<ol>
  <li>Press <code>Ctrl+F</code> (or click inside the search box).</li>
  <li>Type part of the item name. Results open in a dropdown after a short pause (or press <code>Enter</code> / click <b>Search</b>).</li>
  <li>Choose the search scope:
    <ul>
      <li><b>Search: All Sets</b> — scans every loaded source set plus the Final Set.</li>
      <li><b>Search: Current Tab</b> — limits results to the active tab.</li>
    </ul>
  </li>
  <li>Clicking any result jumps straight to its exact tab, bank, page, and slot.</li>
</ol>
""",
    },
    {
        "id": "build_export",
        "category": "Search, Build & Export",
        "title": "Build, Verify & Export .SET",
        "keywords": ["build", "verify", "export", "report", "id", "pcm", "usb", "keyboard", "save set"],
        "body": """
<h1>Build, Verify &amp; Export <code>.SET</code></h1>
<p>
  Once your <b>Final Set</b> is ready, click <b>Build &amp; Verify Set</b> in the top bar.
</p>

<h2>What Happens Behind the Scenes?</h2>
<ul>
  <li><b>Full dependency tracking:</b> Follows every link automatically: <code>Style / Perf / Pad → User Sound / DrumKit → MultiSample / DrumSample → SampleEntry → PCM</code>.</li>
  <li><b>Deduplication &amp; ID collision resolution:</b> Identical samples are merged to save RAM. If two unrelated sets share the same 64-bit ID, the engine detects the collision and allocates fresh unique IDs.</li>
  <li><b>Favorite bank names export:</b> Updated Favorite Style bank names are written to <code>GLOBAL/SETUP.GBL</code>.</li>
  <li><b>Automatic verification:</b> After building, the generated <code>.SET</code> is verified and summarized in a report dialog.</li>
</ul>

<h2>Loading Safely onto Your Korg Pa600</h2>
<ol>
  <li>Make sure the build and verification report finished with no errors.</li>
  <li>Copy the generated <code>.SET</code> folder to a USB drive formatted for the keyboard.</li>
  <li><b>Always keep a USB backup of your current keyboard set</b> before loading.</li>
  <li>Insert the USB drive into the Pa600 and load via <code>MEDIA → LOAD</code>.</li>
</ol>
""",
    },
    {
        "id": "shortcuts",
        "category": "Reference & Troubleshooting",
        "title": "Keyboard Shortcuts",
        "keywords": ["shortcuts", "keyboard", "hotkey", "ctrl", "f1", "esc", "enter"],
        "body": """
<h1>Keyboard Shortcuts</h1>

<table>
  <tr>
    <th>Shortcut</th>
    <th>Action</th>
  </tr>
  <tr>
    <td><code>F1</code></td>
    <td>Open Help (context-sensitive inside supported dialogs)</td>
  </tr>
  <tr>
    <td><code>Ctrl+F</code></td>
    <td>Focus the search box and select its text</td>
  </tr>
  <tr>
    <td><code>Ctrl+C</code></td>
    <td>Copy selected item(s)</td>
  </tr>
  <tr>
    <td><code>Ctrl+X</code></td>
    <td>Cut selected item(s) (in Final Set)</td>
  </tr>
  <tr>
    <td><code>Ctrl+V</code></td>
    <td>Paste at the active slot in Final Set</td>
  </tr>
  <tr>
    <td><code>Ctrl + Click</code></td>
    <td>Toggle multi-slot selection</td>
  </tr>
  <tr>
    <td><code>Enter</code></td>
    <td>Run search / confirm input</td>
  </tr>
  <tr>
    <td><code>Esc</code></td>
    <td>Close dialogs and Help window</td>
  </tr>
</table>
""",
    },
    {
        "id": "faq_troubleshooting",
        "category": "Reference & Troubleshooting",
        "title": "FAQ & Troubleshooting",
        "keywords": ["faq", "troubleshooting", "problem", "error", "disabled", "red", "96", "keyboard", "recovery"],
        "body": """
<h1>FAQ &amp; Troubleshooting</h1>

<h3>Why is <b>+ Add to Final Set</b> disabled (grayed out)?</h3>
<p>
  The chosen target slot in the Final Set is already occupied. Pick a free bank, page, or slot — or use <code>Fill free slots</code> mode with Multi-Select.
</p>

<h3>Why is <b>Choose from Performances...</b> disabled in STS?</h3>
<p>
  STS Performance override is supported only for Korg Pa600 <code>PerfV1.0</code> styles. Older style formats do not allow this override.
</p>

<h3>The RAM bar turned red (over <code>96.00 MiB</code>) — what should I do?</h3>
<ul>
  <li>Check the MB breakdown in the Properties panel to find the heaviest styles or sounds.</li>
  <li>Disable unused <code>STS</code> slots to free RAM without deleting the style itself.</li>
  <li>Remove duplicate or unused Styles, Performances, or Pads.</li>
</ul>

<h3>I closed the app by mistake or the PC crashed — is my work lost?</h3>
<p>
  Not necessarily! On next launch, the app checks for the recovery snapshot (<code>autosave_recovery.korgproj</code>) and offers to restore your work.
</p>

<h3>Does the app modify my original <code>.SET</code> folders?</h3>
<p>
  No. Source folders are strictly read-only. Exporting always builds a brand-new <code>.SET</code> folder at the destination you pick.
</p>

<h3>Why do some Korg <code>.SET</code> files have hidden or read-only attributes?</h3>
<p>
  Real Korg <code>.SET</code> folders often carry Windows hidden/system/read-only flags. The app handles those automatically during export.
</p>
""",
    },
]
