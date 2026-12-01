#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 lyra XE1POC
# Modifications (c) 2026: the DB25-D PRO's images beside the DM-32UV's
"""Point the site at a new DM-32UV or DB25-D PRO firmware image. Takes the image's rfoundry-release/1 manifest (made by
tools/release.py in the firmware tree, the image next to it), copies both into firmware/<board>/ (removing that board's old ones)
and rewrites that board's entries in data/releases.json, the list the flasher installs from, and
firmware/<board>/SHA256SUMS. The other radio's entries stay; the DM-32UV's full image stays first (the sync workflow
reads releases[0]). Only a DM-32UV release restamps the pages (the home page offers its image).

    python tools/set_firmware.py path/to/rfoundry-<board>-<version>.json [variant.json ...]   (one board per call)

Refuses a manifest for another radio, one that says it includes the codec, an image that doesn't match it, and an
image that would reach the codec's flash window: this repository must never carry the AMBE codec.
"""
import datetime
import hashlib
import html
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The radios this site hosts, in releases.json order, and the name the flasher shows for each one's images
NAMES = {"dm32": "NXDN-P25-DM32 ", "db25d": "NXDN-P25-DB25D "}


def board_dir(board):
	return os.path.join(ROOT, "firmware", board)
PAGES = ("index.html", "404.html", "flash/index.html", "codeplug/index.html",
	 "en/index.html", "en/404.html", "en/flash/index.html", "en/codeplug/index.html")


def read_release(man_path):
	with open(man_path, encoding="utf-8") as f:
		m = json.load(f)
	if m.get("format") != "rfoundry-release/1" or m.get("board") not in NAMES:
		sys.exit("not a DM-32UV or DB25-D PRO rfoundry-release/1 manifest")
	board = m["board"]
	name = m["image"]["file"]
	with open(os.path.join(os.path.dirname(os.path.abspath(man_path)), name), "rb") as f:
		image = f.read()
	sha = hashlib.sha256(image).hexdigest()
	if len(image) != m["image"]["size"] or sha != m["image"]["sha256"]:
		sys.exit("%s doesn't match its manifest" % name)
	end = int(m["ranges"][0]["addr"], 16) + len(image)
	if m["codec"]["included"] or "codec" in name or any(end > int(w["addr"], 16) for w in m["codec"]["windows"]):
		sys.exit("refused: %s would carry or reach the codec" % name)
	base = name[:-len(".bin")]
	# The same entry shape as site/rfoundrysite/build.py release_list().
	entry = {"board": board, "variant": m.get("variant", "full"), "version": m["version"], "name": NAMES[board] + m["version"], "git": m.get("git"),
		 "git_time": m.get("git_time"), "features": m.get("features", ""), "off": m.get("off"),
		 "image": "firmware/%s/%s" % (board, name), "manifest": "firmware/%s/%s.json" % (board, base),
		 "size": len(image), "sha256": sha}
	return entry, m, image


def main(man_paths):
	releases = [read_release(path) for path in man_paths]
	releases.sort(key=lambda value: value[0]["variant"] != "full")
	full = releases[0][0]
	presets = {entry["variant"] for entry, _, _ in releases}
	names = {entry["image"] for entry, _, _ in releases}
	if full["variant"] != "full" or len(presets) != len(releases) or len(names) != len(releases):
		sys.exit("expected one full image and at most one image per variant")
	if any(m.get("git_full") != releases[0][1].get("git_full") or e["version"] != full["version"] for e, m, _ in releases):
		sys.exit("all variants must come from the same firmware release")
	board = full["board"]
	if any(e["board"] != board for e, _, _ in releases):
		sys.exit("one radio's images per call")
	DIR = board_dir(board)
	os.makedirs(DIR, exist_ok=True)
	for old in os.listdir(DIR):
		if old.startswith("rfoundry-%s-" % board):
			os.remove(os.path.join(DIR, old))
	sums = []
	for entry, m, image in releases:
		name = os.path.basename(entry["image"])
		manifest_name = os.path.basename(entry["manifest"])
		with open(os.path.join(DIR, name), "wb") as f:
			f.write(image)
		text = json.dumps(m, indent=2) + "\n"
		with open(os.path.join(DIR, manifest_name), "w", encoding="utf-8", newline="\n") as f:
			f.write(text)
		sums.append("%s  %s\n%s  %s\n" %
			    (entry["sha256"], name, hashlib.sha256(text.encode()).hexdigest(), manifest_name))
	with open(os.path.join(DIR, "SHA256SUMS"), "w", encoding="ascii", newline="\n") as f:
		f.writelines(sums)
	path = os.path.join(ROOT, "data", "releases.json")
	with open(path, encoding="utf-8") as f:
		others = [e for e in json.load(f)["releases"] if e.get("board", "dm32") != board]
	listed = others + [e for e, _, _ in releases]
	# by radio, the DM-32UV first; inside one radio the full image first, then the order given
	listed.sort(key=lambda e: list(NAMES).index(e.get("board", "dm32")))
	with open(path, "w", encoding="utf-8", newline="\n") as f:
		f.write(json.dumps({"releases": listed}, indent=1, ensure_ascii=False) + "\n")
	pages = stamp_pages(full) if board == "dm32" else 0
	print("%s, %d firmware variants, data/releases.json and %d pages updated" %
	      (full["version"], len(releases), pages))


# The footer's stamp ("Changelog · <site git> · <site build time>") stayed at the last site build, so after a firmware
# sync every page still showed the old date: it names the firmware the site offers instead, with that build's time
STAMP = re.compile(r'(<p class="build-stamp">.*?</a>) · [^<]* · <time datetime="[^"]*">[^<]*</time></p>')


def stamp_home(text, root, entry):
	fields = {
		"version": entry["version"],
		"size": str(entry["size"]) + " B",
		"sha256": entry["sha256"],
	}
	links = {
		"image": root + entry["image"],
		"manifest": root + entry["manifest"],
		"notes": "https://github.com/donttellmeimcute/DM32-nxdn-p25/releases/tag/v" + entry["version"],
	}
	for key, value in fields.items():
		pattern = rf'(id="fw-{key}">)[^<]*'
		text, count = re.subn(pattern, lambda m: m[1] + html.escape(value), text)
		if count != 1:
			sys.exit("home: expected one firmware " + key + " field")
	for key, value in links.items():
		pattern = rf'(id="fw-{key}" href=")[^"]*(")'
		text, count = re.subn(pattern, lambda m: m[1] + html.escape(value) + m[2], text)
		if count != 1:
			sys.exit("home: expected one firmware " + key + " link")
	return text


def stamp_pages(entry):
	version = entry["version"]
	when = datetime.datetime.fromtimestamp(entry["git_time"] or 0, datetime.timezone.utc)
	stamp = ' · NXDN-P25-DM32 %s · <time datetime="%s">%s</time></p>' % (
		html.escape(version), when.strftime("%Y-%m-%dT%H:%MZ"), when.strftime("%Y-%m-%d %H:%M UTC"))
	count = 0
	for page in PAGES:
		path = os.path.join(ROOT, page)
		with open(path, encoding="utf-8") as f:
			text = f.read()
		stamped, n = STAMP.subn(lambda m: m[1] + stamp, text)
		if n != 1:
			sys.exit("%s: no build stamp to update" % page)
		if page in ("index.html", "en/index.html"):
			stamped = stamp_home(stamped, "../" if page.startswith("en/") else "", entry)
		if stamped != text:
			with open(path, "w", encoding="utf-8", newline="\n") as f:
				f.write(stamped)
			count += 1
	return count


if __name__ == "__main__":
	if len(sys.argv) < 2:
		sys.exit(__doc__)
	main(sys.argv[1:])
