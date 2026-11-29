defmodule Cairn.Config.Profile do
  @moduledoc """
  A hardware profile: one YAML file naming choices from menus the code
  exposes, attached to a plugin group by name (`profile: <name>` on an entry
  of `plugins:`).

  A profile is **data composing curated code**, not free knob tuning: every
  field names something that already exists — a Rust model family, a
  backend, a tracker stage. Config load enforces the shape of that naming:
  unknown keys, malformed bands, illegal stage compositions, and the type of
  every field the model half reads (`model:` a mapping of path strings,
  `model_profile:`/`decoder:`/`labels:` strings, `experimental:` a boolean)
  are rejected here. So are names outside the menus — `backend:` and
  `decoder:` against the node's board (`Cairn.Stage.Board`),
  `model_profile:` against the Rust catalog's decode contracts and their
  families — and two backend/family combinations: a fused-NMS export on a
  backend that cannot run the op, and a family that the backend's
  `conversions`, where it has them, does not list as proven, which
  `experimental: true` turns from an error into a warning (see
  `check_capabilities/5`).
  `Cairn.Config` rejects a group's profile whose model artifact or labels file
  is missing, that names no CPU twin its backend needs (a named twin missing
  on disk only warns), or whose backend its board marks experimental without
  both acknowledgements (see "The model half" below).

  Profiles are files, never inline config: shipped ones live in
  `priv/profiles/*.yml`, then the board's `profiles_dir/0`, then operator
  ones in the directories the top-level `profile_dirs:` key lists; a later
  file wins a name collision (with a warning saying so). Only the first two
  are the release's own, and only a ladder rung in one of those may name a
  file to fetch (`sha256:` and `url:`) instead of a model path, or a CPU
  twin to fetch (`twin_sha256:` and `twin_url:`) instead of `model.onnx`.

  `docs/profile-authoring.md` is the operator-facing half of this module: the
  menus, the errors, and the two rules the schema cannot express.

  ## Schema

  Every key. The profiles cairn ships are worked examples of it, with
  their reasoning in their own comments:

  ```yaml
  # <a profile_dirs entry>/example.yml
  name: example              # optional; must match the filename when present
  tier: 2                    # optional; the capability this profile claims —
                             # 1 = presence detection, 2 = accurate MOT.
                             # Absent = no tier semantics (today's behavior).
  experimental: false        # true before any group may run a backend the
                             # board marks experimental
  backend: ort               # one of the backends the node's board offers
  model:                     # per-backend artifact paths; onnx: is also the
                             # FP32 CPU twin a backend the CPU cannot run
                             # needs (its capability's cpu_twin)
    onnx: models/yolox_nano.onnx
  model_profile: yolox       # Rust catalog family name
  input_size: 416            # square N, or WxH (640x384) for a rectangle
  decoder: auto              # the video decode path, not the backend
  labels: models/coco.names
  fps_band: [4, 8]           # declared, not measured (D-P5)
  sample_fps: 6              # optional; the cameras' sample rate when set. fps_band
                             # validates it but a band alone supplies nothing (D-P4)
  tracking:                  # stage presence + params, plus band-tuned bounds
    bbd: true                # listed; a params mapping lists it too (and no
                             # shipped stage reads one — see `stages/1`)
    oru: { }                 # equivalent to true
    ocr: true                # observation-centric recovery; listed the same way
    twin_mint: true          # presence, not a default — omit to delist
    max_unseen_ms: 3000
    max_live_tracks: 128
    stationary_after_ms: 10000
    tracker: cairn          # which tracker core the group's cameras run
  ```

  A LADDER profile is the other shape, and the two never mix in one file:
  `model_ladder:` is mutually exclusive with `model:`/`input_size:`/
  `sample_fps:`/`fps_band:`, because the resolved rung is the model and the
  rate is derived from its budget (D-L4). It requires `tier: 1` and
  `supported_cameras:`:

  ```yaml
  # <a profile_dirs entry>/ladder-example.yml
  tier: 1
  backend: qnn
  experimental: true
  labels: models/coco.names   # shared by every rung, like decoder:
  model_ladder:               # ordered most accurate first — the AUTHOR's
    - model:                  # claim, unchecked; engine_budget is measured
        qnn: packs/26m.onnx   # passes/s; ordering rule: reachability
      model_profile: yolo26   # a rung's own family; absent = the top-level one
      input_size: 640
      engine_budget: 17
      pack: yolo26m           # skipped (warned) while its artifact is absent
    - sha256: <64 hex>        # the release's own profiles only: the file is
      url: https://h/s.onnx   # fetched, usable once it hashes to sha256:; any
      input_size: 640         # model: then holds only a twin
      engine_budget: 30
      twin_sha256: <64 hex>   # the twin fetched the same way, for a backend
      twin_url: https://h/t   # that needs one; model.onnx then names none
    - model:
        qnn: models/nano.onnx
      model_profile: yolox
      input_size: 416
      engine_budget: 75
  supported_cameras: 40       # the support CLAIM, enforced as a bound; the
                              # non-pack rungs alone must cover it (Apache-
                              # complete) = the last non-pack rung's reach
  ```

  Resolution is static, at config load: `Cairn.Config`
  picks the first rung whose budget covers the configured fleet and derives
  each camera's `sample_fps` from it.

  The `tracking:` block expresses **presence, not order** (D-P2): a stage
  key present means listed, absent means not, and the tracker's fixed
  insertion points decide where each runs. The block itself is the stage
  list — present-but-empty means "run nothing", while omitting the block
  entirely means the profile says nothing about tracking and the camera's
  boolean flags stand. The translated lists are
  validated against every stage's declared constraints at load
  (`Cairn.Tracker.Stage.validate_lists/1`) — an illegal composition fails
  the config load, since the tracker has no error channel.

  ## The model half

  The six model fields render once, through `native_config/1`, into the
  in-VM engine's init config (`Cairn.Native.Config.normalize/1`'s
  vocabulary): the `model:` entry for this profile's own backend,
  `model_profile`, `input_size`, `decoder`, `labels`, `sample_fps`.
  `model/1` is the shared table `native_config/1` and validation both walk.
  (Until membrane port phase 6 the same table also rendered a plugin argv;
  that path is gone.)

  An unset field is dropped: `Cairn.Native.Config.normalize/1` defaults
  `decoder` and `sample_fps` and leaves `model_profile`, `input_size` and
  `labels` `nil`. The engine sniffs a family that is not named (and refuses a
  shape that fits two) and loads no labels without a file. An unset `input_size` is the size the model declares,
  or else the named family's default; a model that declares none is refused when
  no family is named or the named one has no single size (rfdetr). `sample_fps`
  is the one field `fps_band:` never fills in: the band only validates a
  declared `sample_fps:` (D-P4) — it is never the source of the value, so a
  profile with a band and no `sample_fps:` samples at `normalize/1`'s 5. The
  profile is the **single source** of those six (D-P4); the motion and
  track-floor scene knobs are not among them and stay operator-owned (D-P6).

  Four things `Cairn.Config` refuses at load, which is where an operator
  reads diagnostics: a `model:` artifact that is not on disk (for a fetched
  rung, not yet in `Cairn.Artifacts` while a camera runs on it), a `labels:`
  file that is not on disk, a backend whose capability asks for a CPU twin
  named neither by `model.onnx` nor by a rung's `twin_sha256:` (a named
  twin that is not on disk, or a fetched one not yet in `Cairn.Artifacts`,
  only warns: health then has no baseline), and a group running a backend
  its board marks experimental (D-P10) unless the profile declares
  `experimental: true` *and* the group sets `allow_experimental: true`. The
  file paths are checked only for a profile some group actually runs, so a
  board profile for hardware this node does not have costs it nothing.

  Parsed on `Cairn.Config`'s `add_error/2`/`add_warning/2` contract like
  its `Camera`/`PluginGroup` siblings.
  """

  alias Cairn.Config
  alias Cairn.Stage.Capabilities
  alias Cairn.Tracker.Stage

  @known_keys ~w(name experimental backend model model_profile input_size decoder labels
                 fps_band sample_fps tracking tier model_ladder supported_cameras)
  @known_rung_keys ~w(model model_profile input_size engine_budget pack sha256 url
                      twin_sha256 twin_url)
  @known_tracking_keys ~w(bbd oru ocr twin_mint max_unseen_ms max_live_tracks stationary_after_ms
                          tracker)
  # The Rust catalog's model families, row for row with `PROFILES` in
  # `plugins/cairn-detect/src/infer/catalog.rs` — family names included, so
  # `model_profile:` is checked against the same set the stage library's
  # `ModelProfile::parse` accepts. The canonical names are the decode
  # contracts a backend's `conversions` lists (`Cairn.Stage.Board`).
  #
  # `nms:` is where suppression happens. `:none` is an NMS-free head (Rust's
  # `nms: None`: yolov10's end-to-end head, rfdetr's queries); `:host_side` is
  # cairn's own suppression in the library's `heads` (`DEFAULT_NMS`), which
  # runs on the CPU whatever executed the model; `:fused` is a family whose
  # export carries the NMS op *inside the graph*. **No shipped family is
  # `:fused`** — every catalog row is one of the first two — so the fused-NMS
  # rule in `check_capabilities/5` cannot fire from today's menu. It is data
  # rather than a comment so that a family added later with a fused export is
  # refused on the NPU backends without anyone having to remember the rule was
  # here.
  @model_families %{
    "yolox" => %{families: [], nms: :host_side},
    "yolov10" => %{
      families: [],
      nms: :none
    },
    # yolo26 belongs to this contract, not yolov10's: the only whole-head
    # exports this stack can run are end2end=False (the NMS-free tail
    # segfaults quantized QNN), whose raw head is the yolov8 contract —
    # device-proven on yolo26m 2026-08-19.
    "yolov8" => %{
      families: ["yolov9", "yolo11", "yolov11", "yolo26"],
      nms: :host_side
    },
    "rfdetr" => %{
      families: [],
      nms: :none
    },
    "yolov8split" => %{families: [], nms: :host_side},
    "yolov9split" => %{families: [], nms: :host_side},
    "yolo26split" => %{families: [], nms: :host_side}
  }

  @stage_modules %{
    "bbd" => {:bbd, Stage.Bbd},
    "oru" => {:oru, Stage.Oru},
    "ocr" => {:ocr, Stage.Ocr},
    "twin_mint" => {:twin_mint, Stage.TwinMint}
  }

  # The ascending capability ladder (`tier:`): 1 is presence detection, 2 is
  # accurate MOT + persistence; higher rungs are reserved for capabilities
  # that do not exist yet (ALPR, facial identification, …), so validation
  # names the rungs that ship today and widens as they do — the schema shape
  # never changes. Distinct from `Camera.tier()`, the per-label score
  # thresholds `policy/2` carries as `:track`/`:record`: that word predates
  # this ladder and names a different axis.
  @tiers [1, 2]

  # The model ladder's rate bounds, tier by tier. Both numbers are nominal
  # SampleGate rates; resolution divides budgets against the EFFECTIVE rate
  # (`effective_rate/1`) because the gate quantizes to the frame grid —
  # "2 fps" delivers 1.875/s, and 40 × 1.875 = 75.0 is exactly the measured
  # nano budget, where the nominal 2 would refuse the measured fleet
  # (tier1-capacity-20260814). Tier 2 has no row on purpose: its floor waits
  # on bar-verified rungs (tier2-accuracy), so `model_ladder` is refused
  # there rather than resolved against a floor nobody measured.
  @ladder_floors %{1 => %{floor_fps: 2, cap_fps: 10}}

  # The substream frame grid the capacity campaign measured on (true 15 fps,
  # pts deltas uniformly 6000/90kHz). `effective_rate/1` is a claim about
  # this grid; a fleet on a different substream rate shifts the effective
  # rates, which the authoring guide says to an author's face.
  @substream_grid_fps 15

  defstruct name: nil,
            tier: nil,
            experimental: false,
            backend: "ort",
            model: %{},
            model_profile: nil,
            input_size: nil,
            decoder: nil,
            labels: nil,
            fps_band: nil,
            sample_fps: nil,
            # The ordered rung list (`model_ladder:`), nil for a single-model
            # profile, and the camera count it claims. `resolved_rung` is
            # written by `Cairn.Config`'s load-time resolution, never parsed:
            # the selected rung's map, whose `model`, `model_profile` and
            # `input_size` are also lowered into the fields above, with the
            # `sample_fps` it affords, so everything downstream reads a ladder
            # profile as the single-model profile it resolved to.
            model_ladder: nil,
            supported_cameras: nil,
            resolved_rung: nil,
            # The stage presence map (atom key → params map), nil when the
            # file had no `tracking:` block at all — absence speaks (see the
            # moduledoc) — plus the three band-tuned tracker bounds and the
            # tracker core the group runs (nil where the file set none).
            stages: nil,
            max_unseen_ms: nil,
            max_live_tracks: nil,
            stationary_after_ms: nil,
            tracker: nil

  @type t :: %__MODULE__{}

  @typedoc """
  One model family's row: the `model_profile:` spellings that resolve to it,
  and where its suppression happens.
  """
  @type family :: %{families: [String.t()], nms: :fused | :host_side | :none}

  @doc """
  What `backend` accepts, from the node's board (`Cairn.Stage.Board.backends/0`).

  Raises on a backend outside the board's menu — every caller has already had
  `check_backend/3` reject one.
  """
  @spec capabilities(String.t()) :: Cairn.Stage.Board.capabilities()
  def capabilities(backend), do: Map.fetch!(backends(), backend)

  @doc """
  The catalog family `name` resolves to (family names included), or `nil` for a name
  no family claims.

  Trimmed and downcased exactly as the stage library's `ModelProfile::parse`
  does, so a name this accepts is one the engine accepts.
  """
  @spec family(term()) :: {String.t(), family()} | nil
  def family(name) when is_binary(name) do
    # Hyphens are spelling, not identity (rf-detr == rfdetr) — normalized
    # here, mirroring the Rust parser, so `families` holds only genuinely
    # different families sharing a contract.
    wanted = name |> String.trim() |> String.downcase() |> String.replace("-", "")

    Enum.find(@model_families, fn {canonical, row} ->
      wanted == canonical or wanted in row.families
    end)
  end

  def family(_other), do: nil

  @doc "The catalog's decode contracts: every canonical name `family/1` resolves to."
  @spec contracts() :: [String.t()]
  def contracts, do: Map.keys(@model_families)

  @doc """
  The `model:` key naming `backend`'s compiled artifact — the one
  `artifact/1` reads.
  """
  @spec artifact_key(String.t()) :: String.t()
  def artifact_key(backend), do: capabilities(backend).artifact

  @doc "The ladder rate bounds for `tier`, or `nil` for a tier no ladder ships on."
  @spec ladder_floor(term()) :: %{floor_fps: pos_integer(), cap_fps: pos_integer()} | nil
  def ladder_floor(tier), do: Map.get(@ladder_floors, tier)

  @doc """
  The rate `Cairn.Stage.SampleGate` actually delivers for a nominal `fps`
  on the measured substream grid: admissions land on frame slots, so the gate
  opens every `ceil(grid / fps)` frames — "2 fps" is 1.875/s. An exact
  divisor (5 → every 3rd frame) is returned undamped although jitter
  measurably degrades it (4.17/s for "5 fps"); overstating demand is the
  conservative side for budget arithmetic. Ladder resolution divides every
  budget against this, never against the nominal rate.
  """
  @spec effective_rate(pos_integer()) :: float()
  def effective_rate(fps) when is_integer(fps) and fps > 0,
    do: @substream_grid_fps / ceil(@substream_grid_fps / fps)

  @doc """
  The model artifact path this profile names for its own backend, or `nil`
  when it names none.

  Verbatim, not resolved: the engine and the canary read it against this
  node's working directory, so anything that rewrote it here would check one
  file and load another.
  """
  @spec artifact(t()) :: String.t() | nil
  def artifact(%__MODULE__{backend: backend, model: model}),
    do: Map.get(model, artifact_key(backend))

  # Where a twin is named: the key `ort`'s own artifact goes under.
  @twin_key "onnx"

  # The six model decisions a profile owns. The motion and track-floor knobs
  # are absent on purpose: they describe the scene, not the model (D-P6).
  @model_fields [
    :model,
    :model_profile,
    :input_size,
    :decoder,
    :labels,
    :sample_fps
  ]

  @doc """
  The model half of the file as fields, `nil` for each one the profile left
  unset — the single source `native_config/1` renders.
  """
  @spec model(t()) :: %{atom() => String.t() | pos_integer() | nil}
  def model(%__MODULE__{} = profile) do
    Map.new(@model_fields, fn field -> {field, model_field(profile, field)} end)
  end

  # The file's `model:` is a mapping of per-backend paths; the rendering
  # carries the one path this profile's own backend loads.
  defp model_field(profile, :model), do: artifact(profile)
  defp model_field(profile, field), do: Map.fetch!(profile, field)

  @doc """
  The model decisions in `Cairn.Native.Config.normalize/1`'s vocabulary, for
  the in-VM engine.

  An unset field is dropped rather than passed as `nil`, and `normalize/1`
  then fills in its default: `decoder: "auto"` and `sample_fps: 5`, the values
  the `cairn-detect` binary's clap gives, and `nil` for the rest.

  `backend:` rides along here; it is not one of the six model fields, and
  nor is `cpu_twin`, the `model.onnx` path, carried only when the backend's
  capability asks for one.
  """
  @spec native_config(t()) :: map()
  def native_config(%__MODULE__{} = profile) do
    profile
    |> model()
    |> Map.put(:cpu_twin, cpu_twin(profile))
    |> Map.reject(fn {_field, value} -> is_nil(value) end)
    |> Map.put(:backend, profile.backend)
  end

  @doc """
  The FP32 ONNX twin this profile names for the CPU baseline, or `nil` when
  its backend needs none or it names none, a fetched twin not yet in the
  store included.
  """
  @spec cpu_twin(t()) :: String.t() | nil
  def cpu_twin(%__MODULE__{backend: backend, model: model}) do
    if cpu_twin?(backend), do: Map.get(model, @twin_key)
  end

  @doc """
  Whether `backend`'s CPU baseline needs an FP32 ONNX twin; `false` for a
  backend outside the board's menu, which `Cairn.Native.Host` can be pinned to.
  """
  @spec cpu_twin?(String.t()) :: boolean()
  # Access, not `.cpu_twin`: on a board whose rows are all false (generic)
  # the type checker infers `false` here and warns that `cpu_twin/1`'s twin
  # branch is dead.
  def cpu_twin?(backend), do: Map.get(backends(), backend, %{})[:cpu_twin] == true

  @doc """
  `rung` with its fetched twin named where a baked one is, once `state`
  (`Cairn.Artifacts.state/1`) has the file; until then with what the store
  said in `twin_state`, for the load's warning. Unchanged on a backend that
  uses no twin, where `model.onnx` can be the rung's own artifact.
  """
  @spec put_fetched_twin(map(), String.t(), (String.t() -> {:ok, Path.t()} | {:missing, term()})) ::
          map()
  def put_fetched_twin(%{twin_sha256: sha256} = rung, backend, state) when is_binary(sha256) do
    if cpu_twin?(backend) do
      case state.(sha256) do
        {:ok, path} -> %{rung | model: Map.put(rung.model, @twin_key, path)}
        missing -> %{rung | twin_state: missing}
      end
    else
      rung
    end
  end

  def put_fetched_twin(rung, _backend, _state), do: rung

  @doc """
  Loads every `*.yml` under `dirs` into a name → profile map.

  Later dirs win name collisions — `Cairn.Config` passes the shipped dir
  first, the board's next and operator `profile_dirs:` last, so an operator
  file shadows both — and each collision is warned about by name, since a silently
  shadowed profile is how a fleet ends up running settings nobody can find
  in a file they are reading.

  Each dir comes with its origin: `:release` for the release's own, where a
  rung may name a file to fetch, `:operator` for the rest.
  """
  @spec load_dirs([{Path.t(), :release | :operator}], map()) :: {%{String.t() => t()}, map()}
  def load_dirs(dirs, acc) do
    Enum.reduce(dirs, {%{}, acc}, fn {dir, origin}, {profiles, acc} ->
      dir
      |> Path.join("*.yml")
      |> Path.wildcard()
      |> Enum.sort()
      |> load_files(profiles, acc, origin)
    end)
  end

  defp load_files(paths, profiles, acc, origin) do
    Enum.reduce(paths, {profiles, acc}, fn path, {profiles, acc} ->
      name = Path.basename(path, ".yml")

      case load_file(path, name, acc, origin) do
        {nil, acc} ->
          {profiles, acc}

        {profile, acc} ->
          {Map.put(profiles, name, profile), warn_shadow(acc, profiles, name, path)}
      end
    end)
  end

  # Warned only once the shadowing file actually parsed: a broken shadow
  # leaves the original in force, and a warning claiming otherwise would send
  # the operator hunting the wrong file.
  defp warn_shadow(acc, profiles, name, path) do
    if Map.has_key?(profiles, name) do
      Config.add_warning(
        acc,
        "profile #{name}: #{path} shadows a previously loaded profile of the same name"
      )
    else
      acc
    end
  end

  defp load_file(path, name, acc, origin) do
    case YamlElixir.read_from_file(path) do
      {:ok, raw} -> parse(raw, name, acc, {origin, path})
      {:error, err} -> {nil, Config.add_error(acc, "profile #{name}: #{Exception.message(err)}")}
    end
  end

  # A rung's two files to fetch: its own artifact and its CPU twin.
  @fetch_keys [{"sha256", "url"}, {"twin_sha256", "twin_url"}]

  @doc """
  `Cairn.Artifacts`' entry for each well-formed file a rung under `dirs`
  names to fetch, twins included, read here because the store starts before
  any config load. A malformed one is skipped, left to the load to report.
  """
  @spec fetch_entries([Path.t()]) :: [
          %{name: String.t(), url: String.t(), sha256: String.t(), twin: boolean()}
        ]
  def fetch_entries(dirs) do
    for dir <- dirs,
        path <- dir |> Path.join("*.yml") |> Path.wildcard() |> Enum.sort(),
        {:ok, %{"model_ladder" => rungs}} when is_list(rungs) <- [YamlElixir.read_from_file(path)],
        %{} = rung <- rungs,
        Map.get(rung, "pack") == nil,
        {sha256_key, url_key} <- @fetch_keys,
        sha256 = Map.get(rung, sha256_key),
        url = Map.get(rung, url_key),
        sha256?(sha256) and https_url?(url),
        uniq: true,
        do: %{
          name: fetch_name(url, sha256),
          url: url,
          sha256: String.downcase(sha256),
          twin: sha256_key == "twin_sha256"
        }
  end

  @doc "The name a fetched rung's file goes by in diagnostics: the URL's last segment."
  @spec fetch_name(String.t(), String.t()) :: String.t()
  def fetch_name(url, sha256) do
    case Path.basename(URI.parse(url).path || "") do
      "" -> sha256
      name -> name
    end
  end

  defp sha256?(value), do: is_binary(value) and value =~ ~r/\A[0-9a-fA-F]{64}\z/

  # The store's transport refuses anything but https; userinfo is a credential
  # this file would publish. `URI.new/1` because the transport parses with it:
  # a URL only the lenient `URI.parse/1` takes would load and fail every fetch.
  defp https_url?(url) when is_binary(url),
    do:
      match?(
        {:ok, %URI{scheme: "https", host: host, userinfo: nil}} when host not in [nil, ""],
        URI.new(url)
      )

  defp https_url?(_url), do: false

  @doc false
  @spec parse(term(), String.t(), map(), {:release | :operator, Path.t()}) :: {t() | nil, map()}
  def parse(raw, name, acc, source) when is_map(raw) do
    acc = Config.warn_unknown(acc, raw, @known_keys, "profile #{name}")

    acc =
      Config.warn_unknown(
        acc,
        Map.get(raw, "tracking"),
        @known_tracking_keys,
        "profile #{name} tracking"
      )

    acc =
      Config.warn_unknown(acc, Map.get(raw, "model"), model_keys(), "profile #{name} model")

    errors_before = length(acc.errors)

    acc =
      acc
      |> check_name(raw, name)
      |> check_backend(raw, name)
      |> check_input_size(raw, name)
      |> check_fps_band(raw, name)
      |> check_sample_fps(raw, name)
      |> check_tracking(raw, name)
      |> check_model(raw, name)
      |> check_string(raw, "model_profile", name)
      |> check_string(raw, "decoder", name)
      |> check_string(raw, "labels", name)
      |> check_experimental(raw, name)
      |> check_model_profile(raw, name)
      |> check_decoder(raw, name)
      |> check_capability_rules(raw, name)
      |> check_tier(raw, name)
      |> check_model_ladder(raw, name, source)
      |> check_supported_cameras(raw, name)
      |> check_ladder_coverage(raw, name)

    if length(acc.errors) > errors_before do
      {nil, acc}
    else
      tracking = Map.get(raw, "tracking")

      profile = %__MODULE__{
        name: name,
        tier: Map.get(raw, "tier"),
        experimental: Map.get(raw, "experimental") || false,
        backend: Map.get(raw, "backend", "ort"),
        model: Map.get(raw, "model") || %{},
        model_profile: Map.get(raw, "model_profile"),
        input_size: Map.get(raw, "input_size"),
        decoder: Map.get(raw, "decoder"),
        labels: Map.get(raw, "labels"),
        fps_band: Map.get(raw, "fps_band"),
        sample_fps: Map.get(raw, "sample_fps"),
        model_ladder: rungs(Map.get(raw, "model_ladder")),
        supported_cameras: Map.get(raw, "supported_cameras"),
        stages: stages(tracking),
        max_unseen_ms: tracking && Map.get(tracking, "max_unseen_ms"),
        max_live_tracks: tracking && Map.get(tracking, "max_live_tracks"),
        stationary_after_ms: tracking && Map.get(tracking, "stationary_after_ms"),
        tracker: tracking && Map.get(tracking, "tracker")
      }

      validate_stage_lists(profile, acc)
    end
  end

  def parse(_raw, name, acc, _source) do
    {nil, Config.add_error(acc, "profile #{name}: must be a YAML mapping")}
  end

  # The presence map the tracker's policy path consumes: an atom key per
  # listed stage, its params map as the value. `true` is shorthand for
  # "listed with defaults" (an empty params map); `false` and absence both
  # mean not listed — presence, not defaults. Params keep their YAML string
  # keys: a stage would read its own vocabulary off them, and converting
  # operator-authored keys to atoms would be manufacturing atoms from input.
  # None of the four stages reads its params today — each takes its constants
  # from its own module — so a params mapping parses, reaches the stage and
  # changes nothing. `docs/profile-authoring.md` says so to an author's face,
  # where it matters more than here.
  #
  # A profile with no `tracking:` block at all gets `nil`, not an empty map:
  # the block *is* the stage list, so its presence — even empty — speaks
  # ("run nothing"), while its absence means the profile said nothing about
  # tracking and the camera's boolean path stands. Without that distinction a
  # backend-only profile would silently delist the twin gate.
  defp stages(nil), do: nil

  defp stages(tracking) do
    Enum.reduce(@stage_modules, %{}, fn {key, {atom, _module}}, stages ->
      case Map.get(tracking, key) do
        true -> Map.put(stages, atom, %{})
        params when is_map(params) -> Map.put(stages, atom, params)
        _absent_or_false -> stages
      end
    end)
  end

  # The Phase 2 validator, fed the exact lists the tracker's translation will
  # build from this profile — the transitional home moving to its permanent
  # one: a failed composition is a failed config load.
  defp validate_stage_lists(profile, acc) do
    lists = %{
      association_one: stage_entry(profile, :bbd),
      association_two: stage_entry(profile, :bbd),
      minting: stage_entry(profile, :twin_mint),
      per_object: stage_entry(profile, :oru),
      recovery: stage_entry(profile, :ocr)
    }

    case Stage.validate_lists(lists) do
      :ok -> {profile, acc}
      {:error, message} -> {nil, Config.add_error(acc, "profile #{profile.name}: #{message}")}
    end
  end

  defp stage_entry(profile, key) do
    {^key, module} = Map.fetch!(@stage_modules, Atom.to_string(key))

    case profile.stages && Map.get(profile.stages, key) do
      nil -> []
      params -> [{module, params}]
    end
  end

  defp check_name(acc, raw, name) do
    case Map.get(raw, "name") do
      nil ->
        acc

      ^name ->
        acc

      other ->
        Config.add_error(
          acc,
          "profile #{name}: name #{inspect(other)} does not match its filename — " <>
            "the filename is the name; drop the key or make them agree"
        )
    end
  end

  defp check_backend(acc, raw, name) do
    backend = Map.get(raw, "backend", "ort")
    board = Cairn.Board.module()
    names = Map.keys(board.backends())

    Config.check(
      acc,
      backend in names,
      "profile #{name}: unknown backend #{inspect(backend)} — the #{board.name()} board " <>
        "provides #{natural_list(names)}"
    )
  end

  # A family this side does not know is one the engine's own parser would
  # refuse at init; naming the menu here costs the operator a config error
  # instead of an engine that never loads. Skipped
  # for a non-string value — `check_string/4` has already spoken about that.
  defp check_model_profile(acc, raw, name) do
    case Map.get(raw, "model_profile") do
      value when is_binary(value) and value != "" ->
        if family(value) do
          acc
        else
          Config.add_error(
            acc,
            "profile #{name}: unknown model_profile #{inspect(value)} " <>
              "(#{family_menu()})"
          )
        end

      _absent_or_already_reported ->
        acc
    end
  end

  # Aliases shown against the family they resolve to, in the library's own
  # `catalog::names` *format*, so an error says what `yolo11` will do. The
  # ordering differs on purpose: Rust renders `PROFILES` declaration order,
  # while a map here has none, so this menu sorts for a deterministic message.
  defp family_menu do
    @model_families
    |> Enum.sort_by(fn {canonical, _row} -> canonical end)
    |> Enum.map_join(", ", fn
      {canonical, %{families: []}} -> canonical
      {canonical, %{families: families}} -> "#{canonical} (or #{Enum.join(families, ", ")})"
    end)
  end

  defp check_decoder(acc, raw, name) do
    case Map.get(raw, "decoder") do
      value when is_binary(value) and value != "" ->
        board = Cairn.Board.module()
        names = board.decoders()

        Config.check(
          acc,
          value in names,
          "profile #{name}: unknown decoder #{inspect(value)} — the #{board.name()} board " <>
            "provides #{natural_list(names)}; decoder: is the video decode path, " <>
            "the inference runtime is backend:"
        )

      _absent_or_already_reported ->
        acc
    end
  end

  # The two rules `docs/profile-authoring.md` §"The capability table, and
  # what it refuses" lists. Both need a backend *and* a family to read: a
  # profile that names no `model_profile:` leaves the family to the engine's
  # own sniffing, and there is nothing here to check it against — which is
  # itself a reason to name the family on a non-ort backend (the authoring
  # guide says so).
  defp check_capability_rules(acc, raw, name) do
    backend = Map.get(raw, "backend", "ort")
    requested = Map.get(raw, "model_profile")

    case {backend?(backend), family(requested)} do
      {true, {canonical, row}} ->
        # `=== true`, not `|| false`: a non-boolean `experimental:` is already
        # an error (`check_experimental/3`, same pipeline), and treating its
        # truthiness as acknowledgement would make the conversion rule's
        # refusal a warning alongside it.
        # Diagnostics carry the name the OPERATOR wrote, the one in their
        # file: yolo11 refused as "yolov8" sends them looking for a name they
        # never wrote.
        experimental = Map.get(raw, "experimental") === true

        check_capabilities(
          acc,
          "profile #{name}",
          {backend, capabilities(backend)},
          experimental,
          {requested, canonical, row}
        )

      _unknown_backend_or_no_family ->
        acc
    end
  end

  @doc false
  # Public so both rules can be exercised against rows no shipped menu holds:
  # a fused family (see `@model_families`), and a backend with `conversions`,
  # of which the generic board has none. `where` opens each diagnostic (the
  # profile, or one of its rungs); `requested` is led by the name the
  # operator wrote. Test coverage leans on both rules being reached through
  # this one function: the conversion rule's fixtures (run where a board
  # backend has `conversions`) prove the parse→here wiring on the public
  # path, direct calls prove each branch — give the rules separate entry
  # points and each needs its own public-path test.
  @spec check_capabilities(
          map(),
          String.t(),
          {String.t(), Cairn.Stage.Board.capabilities()},
          boolean(),
          {String.t(), String.t(), family()}
        ) :: map()
  def check_capabilities(acc, where, {backend, caps}, experimental, requested) do
    {model_profile, _canonical, row} = requested

    acc
    |> Config.check(
      row.nms != :fused or caps.fused_nms,
      "#{where}: #{backend} backend requires an NMS-free family or host-side-NMS " <>
        "decode, and model_profile #{model_profile} fuses the suppression op into its " <>
        "export — its op is not one this runtime implements, so the graph would be " <>
        "declined at load"
    )
    |> check_conversion(where, {backend, caps}, experimental, requested)
  end

  # An acknowledged unproven conversion still loads and runs, so its reason
  # is logged as a warning rather than lost with the error it replaces.
  defp check_conversion(acc, where, {backend, caps}, experimental, {model_profile, canonical, _}) do
    case {Capabilities.conversion(caps, canonical), experimental} do
      {:proven, _experimental} ->
        acc

      {{:unproven, why}, true} ->
        Config.add_warning(
          acc,
          "#{where}: experimental: true loads model_profile #{model_profile}, which is not " <>
            "a proven #{backend} conversion: #{why}"
        )

      {{:unproven, why}, false} ->
        Config.add_error(
          acc,
          "#{where}: model_profile #{model_profile} is not a proven #{backend} conversion: " <>
            "#{why} — experimental: true loads it regardless" <> measurements(caps)
        )
    end
  end

  defp measurements(caps) do
    case Capabilities.evidence(caps) do
      nil -> ""
      evidence -> " (measurements: #{evidence})"
    end
  end

  # Both tier rules in one place: the menu check (the ladder's shipped rungs,
  # see `@tiers`) and the one cross-field contradiction — a tier-1 profile
  # with a `tracking:` block. Tier 1 is presence detection and its pipeline
  # runs no tracker, so a stage list (the block IS one, even empty — see
  # `stages/1`) describes machinery the tier turns off; failing loud beats a
  # profile that reads as if it tuned something. The value, not the key:
  # a bare `tracking:` parses to nil, which everything here (`stages/1`,
  # `check_tracking/3`) reads as "said nothing about tracking" — the
  # contradiction needs the profile to have actually said something. Tier 2
  # requires nothing extra today — its accuracy claims live in docs until the
  # measured tier files ship.
  defp check_tier(acc, raw, name) do
    case Map.get(raw, "tier") do
      nil ->
        acc

      tier when tier in @tiers ->
        Config.check(
          acc,
          tier != 1 or is_nil(Map.get(raw, "tracking")),
          "profile #{name}: tier 1 is presence detection and runs no tracker — " <>
            "remove the tracking: block or claim tier: 2"
        )

      other ->
        Config.add_error(
          acc,
          "profile #{name}: unknown tier #{inspect(other)} — the capability ladder " <>
            "ships #{natural_list(Enum.map(@tiers, &Integer.to_string/1))} today " <>
            "(1 = presence detection, 2 = accurate MOT); higher rungs are reserved"
        )
    end
  end

  # The struct's rung shape: atom keys, only built once every check passed, so
  # construction may assume the raw shapes are valid. `model_profile` stays
  # nil where a rung leans on the profile-level family; resolution coalesces.
  # A fetched rung's `model` lacks the backend's artifact, and a fetched
  # twin's lacks `onnx`, until `Cairn.Config` puts the store's path there
  # (`twin_state`, then, holds why it has not).
  defp rungs(nil), do: nil

  defp rungs(list) do
    Enum.map(list, fn rung ->
      %{
        model: Map.get(rung, "model") || %{},
        model_profile: Map.get(rung, "model_profile"),
        input_size: Map.get(rung, "input_size"),
        engine_budget: Map.get(rung, "engine_budget"),
        pack: Map.get(rung, "pack"),
        sha256: if(sha256 = Map.get(rung, "sha256"), do: String.downcase(sha256)),
        url: Map.get(rung, "url"),
        twin_sha256: if(sha256 = Map.get(rung, "twin_sha256"), do: String.downcase(sha256)),
        twin_url: Map.get(rung, "twin_url"),
        twin_state: nil
      }
    end)
  end

  # The ladder schema (D-L4, tier1-ladder plan). List order is the AUTHOR's
  # accuracy claim, most accurate first — nothing here can check mAP — so the
  # one ordering validation is budget reachability (`check_budget_order`): a
  # rung no installation state can reach is dead weight or a misordering,
  # while a rung shadowed only by pack rungs wins exactly when those packs
  # are absent.
  defp check_model_ladder(acc, raw, name, source) do
    case Map.get(raw, "model_ladder") do
      nil ->
        acc

      list when is_list(list) and list != [] ->
        acc
        |> check_ladder_exclusions(raw, name)
        |> check_ladder_tier(raw, name)
        |> check_rungs(list, raw, name, source)
        |> check_budget_order(list, raw, name)

      other ->
        Config.add_error(
          acc,
          "profile #{name}: model_ladder must be a non-empty list of rungs, " <>
            "got #{inspect(other)}"
        )
    end
  end

  # D-L4: the ladder is the model AND rate authority — a profile declaring
  # any of the four alongside it is contradicting its own resolution, refused
  # in one error naming every offender. `input_size` rides the rule because
  # it is per-rung (640 vs 416 rungs are the normal case), so a top-level
  # value could only ever be shadowed — the inert-key trap.
  @ladder_exclusive ~w(model sample_fps fps_band input_size)
  defp check_ladder_exclusions(acc, raw, name) do
    case Enum.filter(@ladder_exclusive, &Map.has_key?(raw, &1)) do
      [] ->
        acc

      keys ->
        Config.add_error(
          acc,
          "profile #{name}: model_ladder is mutually exclusive with " <>
            "#{Enum.join(keys, ", ")} — the resolved rung is the model, and " <>
            "sample_fps is derived from its budget (the ladder is the rate authority)"
        )
    end
  end

  # Resolution needs a floor rate, and only the tiers in `@ladder_floors`
  # have a measured one. Skipped for a tier `check_tier/3` already refused —
  # one unknown value, one error.
  defp check_ladder_tier(acc, raw, name) do
    case Map.get(raw, "tier") do
      nil ->
        Config.add_error(
          acc,
          "profile #{name}: model_ladder requires tier: — resolution divides rung " <>
            "budgets against the tier's floor rate; declare tier: 1"
        )

      tier when tier in @tiers ->
        Config.check(
          acc,
          ladder_floor(tier) != nil,
          "profile #{name}: model_ladder is not available at tier #{tier} yet — a " <>
            "tier-#{tier} ladder needs every rung bar-verified and a measured floor " <>
            "rate, and neither exists today; tier 1 is the ladder tier that ships"
        )

      _already_refused ->
        acc
    end
  end

  defp check_rungs(acc, list, raw, name, source) do
    backend = Map.get(raw, "backend", "ort")

    list
    |> Enum.with_index(1)
    |> Enum.reduce(acc, fn {rung, index}, acc ->
      check_rung(acc, rung, index, backend, raw, name, source)
    end)
  end

  defp check_rung(acc, rung, index, backend, raw, name, source) when is_map(rung) do
    where = "profile #{name} model_ladder rung #{index}"

    acc
    |> Config.warn_unknown(rung, @known_rung_keys, where)
    |> Config.warn_unknown(Map.get(rung, "model"), model_keys(), "#{where} model")
    |> check_rung_model(rung, index, backend, name)
    |> check_rung_fetch(rung, index, backend, name, source)
    |> check_input_size(rung, name, "model_ladder rung #{index} input_size")
    |> check_rung_required(rung, "input_size", index, name)
    |> check_rung_budget(rung, index, name)
    |> check_rung_pack(rung, index, name)
    |> check_rung_model_profile(rung, index, backend, raw, name)
  end

  defp check_rung(acc, rung, index, _backend, _raw, name, _source) do
    Config.add_error(
      acc,
      "profile #{name}: model_ladder rung #{index} must be a mapping, got #{inspect(rung)}"
    )
  end

  # Each rung is a model choice for THIS profile's backend, so beyond the
  # top-level `model:` shape rules it must actually carry the backend's
  # artifact key — a rung without one could never be resolved into anything
  # the engine loads — unless it names the file to fetch instead
  # (`check_rung_fetch/6`), when `model:` holds only a twin, if anything.
  defp check_rung_model(acc, rung, index, backend, name) do
    fetched? = fetch_named?(rung)

    case Map.get(rung, "model") do
      model when is_map(model) and model != %{} ->
        acc = check_rung_model_leaves(acc, model, index, name)
        if fetched?, do: acc, else: check_rung_backend_key(acc, model, index, backend, name)

      nil when fetched? ->
        acc

      _absent_or_not_a_map ->
        Config.add_error(
          acc,
          "profile #{name}: model_ladder rung #{index} model must be a mapping of " <>
            "per-backend artifact paths"
        )
    end
  end

  defp check_rung_model_leaves(acc, model, index, name) do
    model
    |> Map.keys()
    |> Enum.sort()
    |> Enum.reduce(acc, fn key, acc ->
      case Map.fetch!(model, key) do
        value when is_binary(value) and value != "" ->
          acc

        value ->
          Config.add_error(
            acc,
            "profile #{name}: model_ladder rung #{index} model.#{key} must be a path " <>
              "string, got #{inspect(value)}"
          )
      end
    end)
  end

  # Skipped for a backend outside the menu — `check_backend/3` already spoke,
  # and there is no artifact key to hold the rung against.
  defp check_rung_backend_key(acc, model, index, backend, name) do
    if backend?(backend) do
      Config.check(
        acc,
        is_binary(Map.get(model, artifact_key(backend))),
        "profile #{name}: model_ladder rung #{index} names no model.#{artifact_key(backend)} " <>
          "artifact for this profile's #{backend} backend — every rung must carry one"
      )
    else
      acc
    end
  end

  # Values, not keys: a bare `sha256:` or `url:` is absent, as everywhere
  # here. Only the release's own files may name a fetch, as only they are
  # read into the store's set (`fetch_entries/1`) — and an operator file
  # making this node download is a door the release does not open. A pack is
  # installed by hand, never fetched, and so is its twin.
  defp check_rung_fetch(acc, rung, index, backend, name, {origin, path}) do
    where = "profile #{name}: model_ladder rung #{index}"
    named = Enum.filter(@fetch_keys, &fetch_named?(rung, &1))

    if origin == :operator do
      Enum.reduce(named, acc, &Config.add_error(&2, operator_fetch(where, path, &1)))
    else
      named
      |> Enum.reduce(acc, fn keys, acc ->
        acc
        |> check_fetch_values(rung, where, keys)
        |> check_fetch_target(rung, where, backend, keys)
      end)
      |> Config.check(
        named == [] or Map.get(rung, "pack") == nil,
        "#{where} is a pack rung, and a pack is installed by hand, never fetched"
      )
      |> Config.check(
        not same_file?(Map.get(rung, "sha256"), Map.get(rung, "twin_sha256")),
        "#{where} twin_sha256 is its own sha256 — the twin is the FP32 export the " <>
          "CPU runs, never the rung's #{backend} artifact"
      )
    end
  end

  defp operator_fetch(where, path, {sha256_key, url_key}) do
    {file, under} =
      if sha256_key == "sha256", do: {"model", "model:"}, else: {"twin", "model.onnx"}

    "#{where} names a file to fetch (#{sha256_key}:/#{url_key}:), which only the " <>
      "release's own profiles may, and #{path} is not one — place the #{file} file " <>
      "by hand and name its path under #{under} instead"
  end

  defp same_file?(a, b),
    do: is_binary(a) and is_binary(b) and String.downcase(a) == String.downcase(b)

  defp fetch_named?(rung, {sha256_key, url_key} \\ {"sha256", "url"}),
    do: Map.get(rung, sha256_key) != nil or Map.get(rung, url_key) != nil

  defp check_fetch_values(acc, rung, where, {sha256_key, url_key}) do
    sha256 = Map.get(rung, sha256_key)
    url = Map.get(rung, url_key)

    acc
    |> Config.check(
      sha256 != nil and url != nil,
      "#{where} needs both #{sha256_key}: and #{url_key}: — the file is fetched from " <>
        "the one and usable only once it hashes to the other"
    )
    |> Config.check(
      sha256 == nil or sha256?(sha256),
      "#{where} #{sha256_key} must be 64 hex characters, got #{inspect(sha256)}"
    )
    |> Config.check(
      url == nil or https_url?(url),
      "#{where} #{url_key} must be an https URL with a host and no user info"
    )
  end

  # Skipped for a backend outside the menu, as `check_rung_backend_key/5` is.
  defp check_fetch_target(acc, rung, where, backend, keys) do
    model = Map.get(rung, "model")
    named? = fn key -> is_map(model) and Map.get(model, key) != nil end

    cond do
      not backend?(backend) ->
        acc

      keys == {"sha256", "url"} ->
        key = artifact_key(backend)

        Config.check(
          acc,
          not named?.(key),
          "#{where} names both a file to fetch and model.#{key} — the fetched file " <>
            "is the rung's #{backend} artifact; drop one"
        )

      cpu_twin?(backend) ->
        Config.check(
          acc,
          not named?.(@twin_key),
          "#{where} names both a CPU twin to fetch and model.#{@twin_key} — two " <>
            "sources for one twin; drop one"
        )

      true ->
        Config.add_warning(
          acc,
          "#{where} names a CPU twin to fetch (twin_sha256:/twin_url:), but the " <>
            "#{backend} backend uses no CPU twin — the file is fetched for nothing; " <>
            "drop both keys"
        )
    end
  end

  # `check_input_size/4` says nothing about an absent key (top-level fields are
  # optional); a rung's `input_size` is not. Tested by value, not key
  # presence: a bare `input_size:` parses to nil, which check_input_size also
  # reads as absent — key presence here would let it through undeclared.
  defp check_rung_required(acc, rung, key, index, name) do
    Config.check(
      acc,
      Map.get(rung, key) != nil,
      "profile #{name}: model_ladder rung #{index} must declare #{key}"
    )
  end

  defp check_rung_budget(acc, rung, index, name) do
    case Map.get(rung, "engine_budget") do
      budget when is_number(budget) and budget > 0 ->
        acc

      other ->
        Config.add_error(
          acc,
          "profile #{name}: model_ladder rung #{index} engine_budget must be a positive " <>
            "number of measured passes/s, got #{inspect(other)}"
        )
    end
  end

  defp check_rung_pack(acc, rung, index, name) do
    case Map.get(rung, "pack") do
      nil ->
        acc

      pack when is_binary(pack) and pack != "" ->
        acc

      other ->
        Config.add_error(
          acc,
          "profile #{name}: model_ladder rung #{index} pack must be a pack name string, " <>
            "got #{inspect(other)}"
        )
    end
  end

  # A rung's own family gets `check_model_profile/3`'s menu treatment and
  # `check_capabilities/5`'s backend rules, under the name the rung wrote
  # (see `check_capability_rules/3`). Only a rung that DECLARES a
  # family is checked here — one inheriting the profile-level
  # `model_profile:` was already checked by the top-level chain, and
  # re-running it per rung would report one mistake once per rung.
  defp check_rung_model_profile(acc, rung, index, backend, raw, name) do
    case Map.get(rung, "model_profile") do
      nil ->
        acc

      value when is_binary(value) and value != "" ->
        case {family(value), backend?(backend)} do
          {nil, _any_backend} ->
            Config.add_error(
              acc,
              "profile #{name}: model_ladder rung #{index} unknown model_profile " <>
                "#{inspect(value)} (#{family_menu()})"
            )

          {{canonical, row}, true} ->
            experimental = Map.get(raw, "experimental") === true
            where = "profile #{name}: model_ladder rung #{index}"

            check_capabilities(
              acc,
              where,
              {backend, capabilities(backend)},
              experimental,
              {value, canonical, row}
            )

          {_family, false} ->
            acc
        end

      other ->
        Config.add_error(
          acc,
          "profile #{name}: model_ladder rung #{index} model_profile must be a string, " <>
            "got #{inspect(other)}"
        )
    end
  end

  # Only over budgets that individually parsed — with any rung already
  # errored, an ordering verdict would be noise about a list the author is
  # about to rewrite.
  #
  # The reachability rule, not blanket monotonicity: order is most accurate
  # first, and resolution takes the first rung that fits, so a rung is dead
  # weight only if some ALWAYS-PRESENT earlier rung has at least its budget —
  # then no installation state can ever reach it. A pack rung above it does
  # not condemn it: packs come and go, and a rung that wins exactly when the
  # dominating pack is absent is the design (one ladder for both worlds —
  # yolox_m under yolo26s in qcs6490-tier1). Between two pack rungs the same
  # logic applies: each install state is legitimate.
  defp check_budget_order(acc, list, raw, name) do
    backend = Map.get(raw, "backend", "ort")

    rungs =
      Enum.map(list, fn rung ->
        {is_map(rung) && Map.get(rung, "engine_budget"), is_map(rung) && Map.get(rung, "pack"),
         rung_availability_key(rung, backend)}
      end)

    if Enum.all?(rungs, fn {budget, _pack, _key} -> is_number(budget) and budget > 0 end) do
      rungs
      |> Enum.with_index(1)
      |> Enum.reduce({acc, 0, %{}}, fn {{budget, pack, key}, index}, {acc, fixed_max, shared} ->
        check_rung_reachable(acc, budget, pack, key, index, fixed_max, shared, name)
      end)
      |> elem(0)
    else
      acc
    end
  end

  # What installation actually checks (`Cairn.Config.resolve_ladder/3` stats
  # the ACTIVE backend's artifact), so two rungs naming the same path there
  # share availability even when their model maps differ in entries nothing
  # reads. Outside the backend menu there is no artifact key — the whole
  # model map stands in, and `check_backend/3` already errored.
  defp rung_availability_key(rung, backend) do
    if backend?(backend) do
      is_map(rung) &&
        rung |> Map.get("model", %{}) |> then(&(is_map(&1) && Map.get(&1, artifact_key(backend))))
    else
      is_map(rung) && Map.get(rung, "model")
    end
  end

  # A rung's shadow is every earlier rung that can never be absent while this
  # one is available: the always-present (non-pack) rungs, plus pack rungs
  # sharing its availability key (the active backend's artifact path) —
  # same-artifact rungs are installed and absent together and "the
  # pack is absent" can never free the later one. The guards restate what
  # `check_budget_order` proved collectively — inference cannot carry the
  # Enum.all? into the reduce, and unguarded comparisons there read as
  # possible struct comparison.
  defp check_rung_reachable(acc, budget, pack, key, index, fixed_max, shared, name)
       when is_number(budget) and is_number(fixed_max) do
    shadow = bigger(fixed_max, Map.get(shared, key, 0))

    acc =
      Config.check(
        acc,
        budget > shadow,
        "profile #{name}: model_ladder rung #{index} budgets #{budget}, but a rung " <>
          "above it that is never absent while this one is available already " <>
          "budgets #{shadow} — order is most accurate first and resolution takes " <>
          "the first fit, so no installation state can ever reach this rung"
      )

    if pack == nil do
      {acc, bigger(fixed_max, budget), shared}
    else
      {acc, fixed_max, Map.update(shared, key, budget, &bigger(&1, budget))}
    end
  end

  defp bigger(a, b) when is_number(a) and is_number(b), do: if(a >= b, do: a, else: b)

  # `supported_cameras:` is the ladder's support CLAIM — the camera count the
  # file stands behind — and resolution enforces it as a bound: a fleet past
  # it is refused even when a rung's budget would cover it (`Cairn.Config`'s
  # resolve pass). So a ladder without one has nothing to enforce and nothing
  # for the Apache-complete invariant to hold against — required together. On
  # a single-model profile the key parses but nothing reads it, and an
  # operator who wrote it meant it to do something, so the inert case warns
  # rather than passing silently. A bare integer, not the design sketch's
  # {min, max} mapping: a minimum fleet size never grew semantics, so it was
  # dropped rather than enforced (Ben, 2026-08-15).
  defp check_supported_cameras(acc, raw, name) do
    # `!= nil`, not `has_key?`: a bare `model_ladder:` parses to nil, which
    # this whole module reads as "said nothing" (the `tracking:` rule) — a
    # key-presence test here would make the one check disagree with every
    # other reader of the key.
    ladder? = Map.get(raw, "model_ladder") != nil

    case Map.get(raw, "supported_cameras") do
      nil ->
        Config.check(
          acc,
          not ladder?,
          "profile #{name}: model_ladder requires supported_cameras — the claimed " <>
            "camera count is what resolution bounds and the Apache-complete " <>
            "invariant holds against"
        )

      max when is_integer(max) and max > 0 ->
        if ladder? do
          acc
        else
          Config.add_warning(
            acc,
            "profile #{name}: supported_cameras has no effect without model_ladder — " <>
              "nothing reads it on a single-model profile"
          )
        end

      other ->
        Config.add_error(
          acc,
          "profile #{name}: supported_cameras must be the maximum camera count this " <>
            "profile claims support for (a positive integer), got #{inspect(other)}"
        )
    end
  end

  # The Apache-complete invariant (D-L2, Ben 2026-08-14): the shipped
  # container is complete on its non-pack rungs alone. Packs raise accuracy
  # at a given fleet size; they never extend nominal support or become
  # load-bearing for any camera count — so the non-pack rungs by themselves
  # must cover the ladder's own declared max at the tier's floor rate, and a
  # ladder that leans on packs for any count is an authoring error. Pure
  # arithmetic over the file, so it runs at parse rather than waiting for a
  # group to use the profile; guarded on every input having parsed, since a
  # coverage verdict about a malformed ladder is noise.
  defp check_ladder_coverage(acc, raw, name) do
    with rungs when is_list(rungs) and rungs != [] <- Map.get(raw, "model_ladder"),
         true <- Enum.all?(rungs, &valid_rung_for_coverage?/1),
         max when is_integer(max) and max > 0 <- Map.get(raw, "supported_cameras"),
         %{floor_fps: floor_fps} <- ladder_floor(Map.get(raw, "tier")) do
      floor_rate = effective_rate(floor_fps)

      # `!= nil`, not `has_key?`: a bare `pack:` parses to nil, and every
      # other reader (`check_rung_pack/4`, resolution's skip split) reads
      # that as a non-pack rung — coverage must count it on the same side.
      case rungs
           |> Enum.reject(&(Map.get(&1, "pack") != nil))
           |> Enum.map(&Map.get(&1, "engine_budget")) do
        [] ->
          Config.add_error(
            acc,
            "profile #{name}: every model_ladder rung is a pack rung — the shipped " <>
              "container must cover the full supported_cameras range with no pack " <>
              "installed (Apache-complete invariant)"
          )

        budgets ->
          covered = trunc(Enum.max(budgets) / floor_rate)

          Config.check(
            acc,
            covered >= max,
            "profile #{name}: the non-pack rungs alone cover ~#{covered} cameras at " <>
              "tier #{Map.get(raw, "tier")}'s #{floor_fps} fps floor (largest non-pack " <>
              "budget #{Enum.max(budgets)} passes/s ÷ #{floor_rate}/s effective), but " <>
              "supported_cameras claims #{max} — packs may raise accuracy, never " <>
              "coverage (Apache-complete invariant); lower the claim or add a non-pack rung"
          )
      end
    else
      _malformed_elsewhere -> acc
    end
  end

  # nil-or-binary, never a key-presence test: a bare `pack:` (nil) is a
  # non-pack rung like everywhere else, and treating it as malformed here
  # would silently skip the coverage invariant for the whole ladder.
  defp valid_rung_for_coverage?(rung) do
    is_map(rung) and is_number(Map.get(rung, "engine_budget")) and
      Map.get(rung, "engine_budget") > 0 and
      (is_nil(Map.get(rung, "pack")) or is_binary(Map.get(rung, "pack")))
  end

  defp backends, do: Cairn.Board.module().backends()
  defp backend?(backend), do: Map.has_key?(backends(), backend)
  defp model_keys, do: backends() |> Map.values() |> Enum.map(& &1.artifact)

  # "a, b or c" — enumerated from the table rather than hand-written so a value
  # added to one can't be forgotten in the message.
  defp natural_list(list) do
    case Enum.sort(list) do
      [single] -> single
      sorted -> "#{sorted |> Enum.drop(-1) |> Enum.join(", ")} or #{List.last(sorted)}"
    end
  end

  defp check_pos_int(acc, raw, key, name, label) do
    case Map.get(raw, key) do
      nil ->
        acc

      value when is_integer(value) and value > 0 ->
        acc

      other ->
        Config.add_error(
          acc,
          "profile #{name}: #{label} must be a positive integer, got #{inspect(other)}"
        )
    end
  end

  # Stricter than the crate's `InputSize::parse` (which also takes `X`, padding
  # and a `+` sign): the value is stored verbatim and compared by `==` for
  # restart detection, so one spelling per size keeps `"640x384"` and
  # `"640X384"`, or `640` and `"640x640"`, from being a spurious change.
  defp check_input_size(acc, raw, name, label \\ "input_size") do
    case Map.get(raw, "input_size") do
      nil ->
        acc

      value when is_integer(value) and value > 0 ->
        acc

      value when is_binary(value) ->
        case Regex.run(~r/\A([1-9][0-9]*)x([1-9][0-9]*)\z/, value) do
          [_, w, h] when w != h -> acc
          _ -> input_size_error(acc, name, label, value)
        end

      other ->
        input_size_error(acc, name, label, other)
    end
  end

  defp input_size_error(acc, name, label, value) do
    Config.add_error(
      acc,
      "profile #{name}: #{label} must be a positive integer (square) or \"<W>x<H>\" " <>
        "with differing positive integers W and H, got #{inspect(value)}"
    )
  end

  defp check_fps_band(acc, raw, name) do
    case Map.get(raw, "fps_band") do
      nil ->
        acc

      [min, max] when is_number(min) and is_number(max) and min > 0 and min <= max ->
        acc

      other ->
        Config.add_error(
          acc,
          "profile #{name}: fps_band must be [min, max] with 0 < min <= max, got #{inspect(other)}"
        )
    end
  end

  # D-P4, the band-validates-never-supplies rule: absent `sample_fps:` is not
  # an error at any `fps_band`. The `1..30` bound is the one
  # `Cairn.Stage.SampleGate.new/1` requires, so a value this side accepts is
  # one the gate takes. A present-but-out-of-range integer
  # falls straight into the fallback clause below — 0 and 31 fail the guard
  # the same way a float or a string does — so one message covers all three
  # shapes of "not a legal sample_fps" rather than three near-duplicates.
  defp check_sample_fps(acc, raw, name) do
    case Map.get(raw, "sample_fps") do
      nil ->
        acc

      value when is_integer(value) and value >= 1 and value <= 30 ->
        check_sample_fps_band(acc, raw, name, value)

      other ->
        Config.add_error(
          acc,
          "profile #{name}: sample_fps must be an integer between 1 and 30, got #{inspect(other)}"
        )
    end
  end

  # Only fires against a `fps_band:` that itself parsed — a malformed band
  # already has its own error from `check_fps_band/3`, and re-reading it here
  # would either duplicate that message or, worse, misreport a band shape
  # this function was never meant to validate.
  defp check_sample_fps_band(acc, raw, name, value) do
    case Map.get(raw, "fps_band") do
      [min, max] when is_number(min) and is_number(max) and min > 0 and min <= max ->
        # Built as a string, not `inspect([min, max])`: small integers with a
        # named escape (8 is "\b", 12 is "\f", …) make `inspect/1` print the
        # pair as a charlist instead of a list — correct, but unreadable in an
        # error an operator has to act on.
        Config.check(
          acc,
          value >= min and value <= max,
          "profile #{name}: sample_fps #{value} contradicts fps_band [#{min}, #{max}] " <>
            "— a declared sample_fps must fall inside its own fps_band"
        )

      _absent_or_already_reported ->
        acc
    end
  end

  defp check_tracking(acc, raw, name) do
    tracking = Map.get(raw, "tracking")

    if is_nil(tracking) or is_map(tracking) do
      tracking = tracking || %{}
      acc = Enum.reduce(Map.keys(@stage_modules), acc, &check_stage_value(&2, tracking, &1, name))

      Enum.reduce(
        ~w(max_unseen_ms max_live_tracks stationary_after_ms),
        acc,
        &check_pos_int(&2, tracking, &1, name, "tracking.#{&1}")
      )
    else
      Config.add_error(acc, "profile #{name}: tracking must be a mapping")
    end
  end

  # `model:` is the one field `Cairn.Config` reads as a map rather than a
  # scalar (`Profile.artifact/1` does `Map.get(model, key)`) — an untyped
  # value here would raise inside `Config.load/1`, which has no rescue,
  # instead of surfacing through `add_error/2`. Sorted keys so error order is
  # stable across runs.
  defp check_model(acc, raw, name) do
    case Map.get(raw, "model") do
      nil ->
        acc

      model when is_map(model) ->
        model
        |> Map.keys()
        |> Enum.sort()
        |> Enum.reduce(acc, &check_model_value(&2, &1, Map.fetch!(model, &1), name))

      _other ->
        Config.add_error(
          acc,
          "profile #{name}: model must be a mapping of per-backend artifact paths"
        )
    end
  end

  defp check_model_value(acc, _key, value, _name) when is_binary(value) and value != "", do: acc

  defp check_model_value(acc, key, value, name) do
    Config.add_error(
      acc,
      "profile #{name}: model.#{key} must be a path string, got #{inspect(value)}"
    )
  end

  defp check_string(acc, raw, key, name) do
    case Map.get(raw, key) do
      nil ->
        acc

      value when is_binary(value) and value != "" ->
        acc

      other ->
        Config.add_error(acc, "profile #{name}: #{key} must be a string, got #{inspect(other)}")
    end
  end

  defp check_experimental(acc, raw, name) do
    case Map.get(raw, "experimental") do
      nil ->
        acc

      value when is_boolean(value) ->
        acc

      other ->
        Config.add_error(
          acc,
          "profile #{name}: experimental must be true or false, got #{inspect(other)}"
        )
    end
  end

  defp check_stage_value(acc, tracking, key, name) do
    case Map.get(tracking, key) do
      nil ->
        acc

      value when is_boolean(value) ->
        acc

      params when is_map(params) ->
        acc

      other ->
        Config.add_error(
          acc,
          "profile #{name}: tracking.#{key} must be true, false or a params mapping, " <>
            "got #{inspect(other)}"
        )
    end
  end
end
