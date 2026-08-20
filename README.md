<div align="center">

# StarVerus: LLM-Powered Multi-Agent Collaboration for Industrial Rust Code Verification Automation [KDD'26]

<p align="center">
  <a href="https://dl.acm.org/doi/10.1145/3770855.3818485">📄 Paper</a> •
  <a href="./LICENSE">📜 License</a>
</p>
</div>

StarVerus automates specification generation and proof repair for [Verus](https://github.com/verus-lang/verus), a verifier for Rust. It combines bottom-up, call-graph-guided specification generation with contract alignment and a multi-agent repair loop consisting of a planner, specialized repairers, an actor, and a fallback rewriter.

<p align="center">
  <img src="assets/framework.png" alt="StarVerus overview" width="95%"/>
</p>

## Repository Structure

```text
StarVerus/
├── assets/                  # Figures and other project assets
│   └── framework.png
├── configs/                 # Benchmark and FVT configuration files
│   ├── benchmark.example.yaml
│   └── fvt.example.yaml
├── dataset/
│   ├── benchmark/           # Single-file benchmark tasks and metadata
│   │   ├── unverified/      # Benchmark inputs
│   │   ├── verified/        # Verified reference files
│   │   ├── dataset.json
│   │   ├── knn_similar.json
│   │   └── vector_db.pkl
│   └── FVT/                 # Multi-file full-verification tasks
│       ├── unverified/      # Projects used as workflow inputs
│       └── verified/        # Verified project references
├── workflows/
│   ├── benchmark/           # Single-file generation and repair pipeline
│   │   ├── pipeline/        # Pipeline agents, state, and orchestration
│   │   ├── prompt/          # Generation and repair prompts
│   │   ├── utils/           # Model, file, and Verus helpers
│   │   └── run.py           # Benchmark workflow entry point
│   └── fvt/                 # Full-verification-task pipeline
│       ├── aster/           # Shared Rust/Verus support crates
│       ├── core/            # Workflow stages, evaluation, and repair
│       ├── llm/             # Context assembly, prompts, and LLM clients
│       ├── prompt/          # Stage and repair prompts
│       ├── utils/           # Call-graph, verification, and runtime helpers
│       ├── xtask/           # Rust verification helper project
│       └── run.py           # FVT workflow entry point
├── CITATION.cff
├── LICENSE
└── requirements.txt
```

## Installation

Run the following commands from the repository root.

### Python

Install [Miniconda](https://docs.conda.io/projects/miniconda/en/latest/) or [Anaconda](https://www.anaconda.com/download), then create an isolated Python
3.10 environment and install the project dependencies:

```bash
conda create --name starverus python=3.10 -y
conda activate starverus
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### Rust

Install [`rustup`](https://rustup.rs/), which provides both Rust and Cargo, and
select the stable toolchain:

```bash
rustup toolchain install stable
rustup default stable
```

### Verus

StarVerus is tested with Verus release [`0.2025.09.25.04e8687`](https://github.com/verus-lang/verus/releases/tag/release%2F0.2025.09.25.04e8687).
Download the archive for your operating system and architecture from the release
page, extract it to a permanent location, and locate the bundled `verus` and `z3`
executables.

### Verify the Installation

Confirm that each tool is available and that Python and Verus report the expected versions:

```bash
python --version
rustc --version
cargo --version
verus --version
```

Python should report `3.10.x`, and Verus should report release
`0.2025.09.25.04e8687`.

## Configuration

StarVerus uses separate YAML files for the single-file benchmark workflow and
the multi-file FVT workflow:

- [`configs/benchmark.example.yaml`](configs/benchmark.example.yaml) configures benchmark
  generation, contract alignment, proof repair, and model access.
- [`configs/fvt.example.yaml`](configs/fvt.example.yaml) configures the FVT specification and
  repair pipeline, including project-level Verus verification.

For local runs, create machine-specific copies and keep them out of version
control because they contain absolute paths and API credentials:

```bash
cp configs/benchmark.example.yaml configs/benchmark.local.yaml
cp configs/fvt.example.yaml configs/fvt.local.yaml
```

Set `root_dir` according to the selected workflow:

```yaml
# configs/benchmark.local.yaml
root_dir: "/absolute/path/to/StarVerus"
```

```yaml
# configs/fvt.local.yaml
root_dir: "/absolute/path/to/StarVerus/workflows/fvt"
```

Set the absolute paths to the Verus executables in each workflow configuration:

```yaml
# configs/benchmark.local.yaml
verus:
  verus_path: "/absolute/path/to/verus"
```

```yaml
# configs/fvt.local.yaml
verus:
  verus_path: "/absolute/path/to/verus"
  z3_path: "/absolute/path/to/z3"
```

Configure at least one OpenAI-compatible model endpoint. The mapping key is the
model alias passed to `--model_name`; the nested `model_name` is the provider's
actual model identifier:

```yaml
models:
  my-model:
    api_key: "<YOUR_API_KEY>"
    base_url: "https://your-provider.example/v1"
    model_name: "provider-model-name"
    max_n: 1
    is_thinking: false
```

## Quick Start

Activate the `starverus` Conda environment and complete the model and Verus
settings above before running either workflow.

### Benchmark Pipeline

Run the benchmark workflow from the repository root. The following few-shot
example processes the DAFNY2VERUS-COLLECTION split, selects the best generated 
candidate for each task, and then runs contract alignment and proof repair:

```bash
python workflows/benchmark/run.py \
  --config configs/benchmark.local.yaml \
  --mode few-shot \
  --source_bench_dir dataset/benchmark/unverified/DAFNY2VERUS-COLLECTION \
  --model_name my-model \
  --num_workers 5
```

### FVT Pipeline

The FVT workflow generates function specifications in call-graph order, evaluates 
candidates with Verus, and invokes the configured planner, repairer, and actor when 
repair is needed.

Run FVT workflow from the `workflows/fvt` directory:

```bash
cd workflows/fvt

STARVERUS_CONFIG=../../configs/fvt.local.yaml python run.py \
  --project_path ../../dataset/FVT/unverified/fvt1/fvt1-mem-region-init_relate/project_0 \
  --result_save_path ../../outputs/fvt/fvt1
```

The processed project is written to
`outputs/fvt/fvt1/project_0_specification_func/project_0/`. Prompts, evaluation
records, contract-alignment reports, repair histories, and logs are stored beside
it in the same experiment directory.

Generation and repair roles may use different configured model aliases through
`--model_name`, `--planner_model_name`, `--repairer_model_name`, and
`--actor_model_name`. List all available FVT options with:

```bash
cd workflows/fvt
STARVERUS_CONFIG=../../configs/fvt.local.yaml python run.py --help
```

## Citation

If you use StarVerus in academic work, please cite the associated paper. The
repository includes machine-readable citation metadata in
[`CITATION.cff`](CITATION.cff).

## License

StarVerus is released under the [MIT License](LICENSE).
