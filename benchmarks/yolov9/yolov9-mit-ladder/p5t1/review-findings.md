# Docs review findings for c825c7d (independent reviewer) — to apply

Must fix
1. "clean" definition: the new evidence doc defines clean as "no decoder replacing a sample" (parse.py:139). The house record
   (rk3566-capacity-20261126.md:42, :95-96) defines clean as 552 per camera and budgets on the count that read fully clean.
   Use the house rule. With the second pass the 640x384 rung is: 15 = 552 on every camera in both repeats (budget count);
   16, 17, 18 = nothing replaced, some samplers at 548; 19 = miss x2. Apply to: evidence :73-79, :109, :142-144;
   docs/npu-rknn.md ("the most cameras clean in two 300 s cells… sixteen"); cairn_rockchip/README ("each count the most… held clean");
   the profile header ("the most cameras that each kept their full rate through two 300 s cells") and its rung-5 comment.
2. evidence:69 "the parser raised no flag (wedge, no detections, a backend other than `rknn`)" — the parser also raises FAILED
   and MEMSTOP. Write "and the parser raised no flag."
3. evidence:46 the image row's "sha256" column holds prose. Give the artifact tar's sha256 (worklog: 1c458ef9…, use the full
   value only if a source has it) or label the row as an identity, not a hash.

Should fix (prose)
- evidence:172-174 "per-tensor INT8 gives every channel their step" unclear → "and the activation's single INT8 scale is sized
  for them, so the other channels lose resolution." Line :174 is over-wide.
- :174-175 "plain INT8 lost it 8.9 AP (37.70)" → "plain INT8 costs it 8.9 AP (37.70 against 46.57 FP16)".
- :198-199 "time does not depend on calibration" is unmeasured: drop it, or support it with the cells
  ("the shipped build's 84 ms cell p50 is about three of the timing build's 27.2 ms passes").
- :183-184 "The difference has no sign, so … stand for the board" → "The board differs from the simulator in both directions
  (−0.34 to +0.68 AP), so … stand in for the board."
- cairn_rockchip/README Licences: "The YOLOv9 models are not in the image either" follows "not redistributable" and invites
  reading the same status into them → "The YOLOv9 models are not in the image; they are fetched from … whose README carries
  their provenance note."
- cairn_rockchip/README Prerequisites: "come to about 173 MB, beside YOLOX-s's model" → "about 173 MB, plus YOLOX-s's 10 MB
  model" (only if the 10 MB figure can be confirmed from the release asset size; otherwise keep it unquantified but clearer).
- cairn_rockchip/README Install: "until its `.rknn` models have," → "until its `.rknn` models are in place,".
- cairn_rockchip/README intro: "each count the most…" ambiguous over ranges → "the top of each range is the most cameras…".
