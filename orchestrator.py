import signal
import sys
from config import MAX_CYCLES
from memory_manager import build_context, initialize_memory, write_scratch
from cycle import run_cycle, start_run
from tension_controller import TensionController


class Orchestrator:
    """Main orchestration loop for the oscillating cognition system."""

    def __init__(self, seed_topic: str = None, max_cycles: int = None):
        self.seed_topic = seed_topic
        self.max_cycles = max_cycles or MAX_CYCLES
        self.tc = TensionController()
        self.cycle = 0
        self.running = True
        self.history_texts = []
        self.probe_directions = []

        # Handle graceful shutdown
        signal.signal(signal.SIGINT, self._handle_interrupt)

    def _handle_interrupt(self, signum, frame):
        """Handle Ctrl+C gracefully."""
        print("\n[INTERRUPT] Graceful shutdown initiated...")
        self.running = False

    def run(self) -> dict:
        """
        Execute the main oscillation loop.

        Returns:
            Summary dict with final state
        """
        print(f"[ORCHESTRATOR] Starting oscillation (max {self.max_cycles} cycles)")
        initialize_memory()
        start_run(self.seed_topic)

        while self.running and self.cycle < self.max_cycles:
            self.cycle += 1
            print(f"\n{'='*60}")
            print(f"[CYCLE {self.cycle}]")
            print('='*60)

            try:
                cycle_result = self._run_cycle()

                if cycle_result.get("no_add"):
                    print("[SILENCE] System chose intentional silence")

                # Check for diminishing returns
                if self.tc.detect_diminishing_returns():
                    print("[TERMINATION] Diminishing returns detected")
                    break

            except Exception as e:
                print(f"[ERROR] Cycle failed: {e}")
                if self.cycle >= 3:  # Allow some retries early
                    raise

        return self._generate_summary()

    def _run_cycle(self) -> dict:
        """Execute a single oscillation cycle (shared logic in cycle.run_cycle)."""
        temperature = self.tc.get_state()["current_temperature"]
        print(f"\n[DG] Generating artifacts (temp={temperature:.2f})...")
        r = run_cycle(self.tc, self.history_texts,
                      seed_topic=self.seed_topic if self.cycle == 1 else None,
                      temperature=temperature)

        for i, artifact in enumerate(r["artifacts"]):
            tags = ",".join(artifact.get("tags", []))
            print(f"  {i+1}. [{artifact.get('type', '?')}{'|' + tags if tags else ''}] "
                  f"{artifact.get('content', '')[:60]}...")
        write_scratch({"cycle": r["cycle"], "artifacts": r["artifacts"], "temperature": temperature})

        acc = r["critic"]
        print(f"\n[CC] Artifacts in={acc.get('in')} translated={acc.get('translated')} "
              f"unmerged={acc.get('unmerged')} knots={acc.get('knots')} dropped={acc.get('dropped')} "
              f"unaccounted={acc.get('unaccounted')} drop_rate={acc.get('drop_rate')}")
        for model in r["new_models"]:
            print(f"  model: {model[:100]}")
        for knot in r["new_knots"]:
            print(f"  knot:  {knot[:100]}")

        m = r["metrics"]
        print(f"\n[TC] Compression {m['compression_delta']:.2f} | novelty {m['novelty_score']:.2f} | "
              f"knots {m['knot_count']} | divergence intra/cross {m['divergence_intra']} / {m['divergence_cross']}")
        fates = r["ledger"]["fates"]
        print("[LEDGER] " + ", ".join(f"{k}={v['count']}" for k, v in sorted(fates.items())))
        for rec in r["adjustments"].get("recommendations", []):
            print(f"[TC] {rec}")
        if r["adjustments"].get("forced_divergence"):
            print("[TC] FORCED DIVERGENCE triggered for next cycle")

        return {"artifacts": r["artifacts"], "critique": r["critique"], "metrics": m,
                "adjustments": r["adjustments"], "no_add": r["silence"]}

    def _generate_summary(self) -> dict:
        """Generate final summary of the run."""
        context = build_context()

        summary = {
            "total_cycles": self.cycle,
            "crystallized_count": len(context["crystallized"]),
            "open_knots_count": len(context["open_knots"]),
            "final_temperature": self.tc.current_dg_temp,
            "novelty_history": self.tc.history
        }

        print(f"\n{'='*60}")
        print("[SUMMARY]")
        print('='*60)
        print(f"Total cycles: {summary['total_cycles']}")
        print(f"Crystallized models: {summary['crystallized_count']}")
        print(f"Open knots: {summary['open_knots_count']}")
        print(f"Final temperature: {summary['final_temperature']:.2f}")

        if context["crystallized"]:
            print("\nCrystallized Memory:")
            for item in context["crystallized"]:
                print(f"  - {item.get('content', str(item))[:80]}...")

        if context["open_knots"]:
            print("\nOpen Knots:")
            for knot in context["open_knots"]:
                print(f"  - {knot.get('content', str(knot))[:80]}...")

        return summary
