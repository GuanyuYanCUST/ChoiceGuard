from pathlib import Path

p = Path("<WORKSPACE>/experiments/lib/core.py").read_text()
p = p.replace("protocol_version: str = 'h4h5_v1',",
              "protocol_version: str = 'h4h5_v1',\n                 strategy_version: str = 'v1',")
p = p.replace("self.protocol_version = protocol_version",
              "self.protocol_version = protocol_version\n        self.strategy_version = strategy_version")
p = p.replace("codebook=load_codebook(self.codebook_variant))",
              "codebook=load_codebook(self.codebook_variant),\n                strategy_version=self.strategy_version)")
p = p.replace('            "protocol_version": self.protocol_version,',
              '            "protocol_version": self.protocol_version,\n            "strategy_version": self.strategy_version,')
Path("<WORKSPACE>/experiments/lib/core.py").write_text(p)

q = Path("<WORKSPACE>/experiments/run_experiment.py").read_text()
q = q.replace('    ap.add_argument("--rng-seed", type=int, default=None)',
              '    ap.add_argument("--rng-seed", type=int, default=None)\n'
              '    ap.add_argument("--strategy", default="v1", choices=["v1", "v2"])')
q = q.replace("rng_seed=args.rng_seed, mock_transport=transport,",
              "rng_seed=args.rng_seed, mock_transport=transport,\n        strategy_version=args.strategy,")
Path("<WORKSPACE>/experiments/run_experiment.py").write_text(q)
print("patched both")
