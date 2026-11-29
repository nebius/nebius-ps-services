"""Byte-preserving digest memoization, including unsupported-input behavior."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import sys
from unittest import TestCase, main, mock

import workflow_state as state


def original_stable(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()


def original(value):
    return hashlib.sha256(original_stable(value)).hexdigest()


class DigestCacheTests(TestCase):
    def setUp(self):
        self.cache = state._DigestCache()
        patcher = mock.patch.object(state, "_digest_cache", self.cache)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.digest = state.digest

    def test_supported_values_match_original_bytes_and_digest(self):
        values = [None, True, False, 0, 1, -1, 0.0, -0.0, 1.0, 1e100,
                  "", "é😀\n\t\"\\", [], {}, [1, "2", None],
                  {"z": [{"b": False, "a": [0, -0.0]}], "a": "value"}]
        for value in values:
            with self.subTest(value=value):
                expected = (json.dumps(value, sort_keys=True, indent=2,
                                       ensure_ascii=False) + "\n").encode()
                self.assertEqual(state.stable(value), expected)
                self.assertEqual(self.digest(value), original(value))
        self.assertEqual(len(self.cache._entries), len(values))

    def test_equal_content_hits_across_distinct_objects_and_key_order(self):
        with mock.patch.object(state, "stable", wraps=state.stable) as stable:
            one = self.digest({"b": [1, 2], "a": "é"})
            two = self.digest({"a": "é", "b": [1, 2]})
        self.assertEqual(one, two)
        self.assertEqual(stable.call_count, 1)

    def test_mutation_and_return_to_old_content_recompute_key(self):
        value = {"a": [1]}
        with mock.patch.object(state, "stable", wraps=state.stable) as stable:
            first = self.digest(value)
            value["a"].append(2)
            second = self.digest(value)
            self.assertEqual(second, original(value))
            value["a"].pop()
            third = self.digest(value)
        self.assertNotEqual(first, second)
        self.assertEqual(first, third)
        self.assertEqual(stable.call_count, 2)

    def test_miss_hashes_detached_snapshot_without_aba_poisoning(self):
        value = {"items": ["before"]}
        expected = original(value)
        snapshot = state._digest_snapshot

        def change_after_copy(item):
            detached = snapshot(item)
            item["items"][0] = "during"
            return detached

        with mock.patch.object(state, "_digest_snapshot", side_effect=change_after_copy):
            self.assertEqual(self.digest(value), expected)
        self.assertEqual(value, {"items": ["during"]})
        self.assertEqual(self.digest(value), original(value))
        value["items"][0] = "before"
        self.assertEqual(self.digest(value), expected)

    def test_snapshot_detaches_nested_mutable_containers_and_shared_aliases(self):
        child = [1]
        value = {"a": child, "b": child}
        snapshot = state._digest_snapshot(value)
        child.append(2)
        self.assertEqual(snapshot, {"a": [1], "b": [1]})
        self.assertIsNot(snapshot["a"], snapshot["b"])

    def test_custom_container_behavior_is_not_called_by_snapshot(self):
        class CustomDict(dict):
            calls = 0

            def items(self):
                self.calls += 1
                return super().items()

        value = CustomDict(a=1)
        expected = original(value)
        calls = value.calls
        self.assertEqual(self.digest(value), expected)
        self.assertEqual(value.calls, calls + 1)
        self.assertEqual(self.digest(value), expected)
        self.assertEqual(value.calls, calls + 2)
        self.assertFalse(self.cache._entries)

    def test_unsupported_successes_preserve_original_path_without_retention(self):
        class Text(str):
            pass

        for value in [(1, 2), {1: "one"}, {None: "null"}, Text("text"),
                      math.nan, math.inf, -math.inf, {"nested": (1,)}]:
            with self.subTest(value=value):
                with mock.patch.object(state, "stable", wraps=state.stable) as stable:
                    self.assertEqual(self.digest(value), original(value))
                    self.assertIs(stable.call_args.args[0], value)
        self.assertFalse(self.cache._entries)

    def test_original_error_class_arguments_and_unicode_positions_survive(self):
        cycle = []
        cycle.append(cycle)
        for value in [object(), {"x": object()}, {"a": 1, 2: "b"}, cycle,
                      "\ud800", {"nested": ["prefix\udfff"]}]:
            with self.subTest(kind=type(value).__name__):
                try:
                    original(value)
                except (TypeError, ValueError) as expected:
                    with self.assertRaises(type(expected)) as observed:
                        self.digest(value)
                    self.assertEqual(observed.exception.args, expected.args)
                else:
                    self.fail("fixture must exercise an original failure")
        self.assertFalse(self.cache._entries)

    def test_each_snapshot_limit_falls_back_instead_of_rejecting_digest(self):
        child = [1, 2]
        cases = [("_DIGEST_MAX_NODES", 4, [child, child]),
                 ("_DIGEST_MAX_DEPTH", 1, [[1]]),
                 ("_DIGEST_MAX_INPUT_UNITS", 2, "abc"),
                 ("_DIGEST_MAX_INTEGER_BITS", 2, 8),
                 ("_DIGEST_MAX_KEY_BYTES", 3, "é")]
        for name, limit, value in cases:
            with self.subTest(limit=name), mock.patch.object(state, name, limit):
                with mock.patch.object(state, "stable", wraps=state.stable) as stable:
                    self.assertEqual(self.digest(value), original(value))
                    self.assertIs(stable.call_args.args[0], value)
        self.assertFalse(self.cache._entries)

    def test_interpreter_integer_encoding_limit_preserves_original_error(self):
        previous = sys.get_int_max_str_digits()
        try:
            sys.set_int_max_str_digits(640)
            value = 10 ** 700  # Within the snapshot bit bound, beyond JSON's limit.
            with self.assertRaises(ValueError) as expected:
                original(value)
            with self.assertRaises(ValueError) as observed:
                self.digest(value)
            self.assertEqual(observed.exception.args, expected.exception.args)
            self.assertFalse(self.cache._entries)
        finally:
            sys.set_int_max_str_digits(previous)

    def test_recursion_boundary_fallback_keeps_original_call_depth(self):
        def outcome(function, value):
            try:
                return "value", function(value)
            except RecursionError as error:
                return "RecursionError", error.args

        previous = sys.getrecursionlimit()
        outcomes = set()
        try:
            sys.setrecursionlimit(260)
            for depth in range(210, 261):
                value = 0
                for _ in range(depth):
                    value = [value]
                expected = outcome(original, value)
                outcomes.add(expected[0])
                self.assertEqual(outcome(self.digest, value), expected, depth)
        finally:
            sys.setrecursionlimit(previous)
        self.assertEqual(outcomes, {"value", "RecursionError"})
        self.assertFalse(self.cache._entries)

    def test_internal_bypass_errors_do_not_become_public_exception_context(self):
        def capture(function, value):
            try:
                function(value)
            except (TypeError, ValueError) as error:
                return error
            self.fail("fixture must exercise a failure")

        for value in [object(), "\ud800"]:
            expected = capture(original, value)
            observed = capture(self.digest, value)
            self.assertEqual(type(observed), type(expected))
            self.assertEqual(observed.args, expected.args)
            self.assertIsNone(observed.__context__)

    def test_miss_recursion_error_bypasses_without_retaining_partial_result(self):
        value = {"a": 1}
        original_stable = state.stable
        with mock.patch.object(state, "stable", side_effect=[
                RecursionError("extra cache frame"), original_stable(value)]) as stable:
            self.assertEqual(self.digest(value), original(value))
        self.assertEqual(stable.call_count, 2)
        self.assertIs(stable.call_args_list[-1].args[0], value)
        self.assertFalse(self.cache._entries)

    def test_warm_and_cold_cache_preserve_deep_caller_recursion_failures(self):
        def enter(function, value, depth):
            return enter(function, value, depth - 1) if depth else function(value)

        def outcome(function, value, depth):
            try:
                return "value", enter(function, value, depth)
            except RecursionError as error:
                return "RecursionError", error.args

        previous = sys.getrecursionlimit()
        outcomes = set()
        try:
            sys.setrecursionlimit(260)
            for nesting in (0, 3, 8):
                value = 0
                for _ in range(nesting):
                    value = [value]
                for warm in (False, True):
                    self.cache = state._DigestCache()
                    with mock.patch.object(state, "_digest_cache", self.cache):
                        if warm:
                            self.digest(value)
                        for depth in range(200, 260):
                            expected = outcome(original, value, depth)
                            outcomes.add(expected[0])
                            self.assertEqual(outcome(self.digest, value, depth), expected,
                                             (nesting, warm, depth))
        finally:
            sys.setrecursionlimit(previous)
        self.assertEqual(outcomes, {"value", "RecursionError"})

    def test_low_recursion_limit_uses_original_even_for_cached_values(self):
        value = {"a": [1]}
        expected = self.digest(value)
        previous = sys.getrecursionlimit()
        try:
            sys.setrecursionlimit(64)
            with mock.patch.object(state, "stable", wraps=state.stable) as stable:
                self.assertEqual(self.digest(value), expected)
                self.assertIs(stable.call_args.args[0], value)
        finally:
            sys.setrecursionlimit(previous)

    def test_unavailable_frame_inspection_bypasses_and_cancellation_propagates(self):
        value = {"a": [1]}
        for error in (AttributeError("unavailable"), PermissionError("audit denied")):
            with mock.patch.object(state.sys, "_getframe", side_effect=error):
                self.assertEqual(self.digest(value), original(value))
        self.assertFalse(self.cache._entries)
        with mock.patch.object(state.sys, "_getframe", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.digest(value)

    def test_snapshot_walk_does_not_invoke_custom_type_equality(self):
        class Meta(type):
            def __eq__(self, other):
                raise AssertionError("custom metaclass comparison")

        class Custom(metaclass=Meta):
            pass

        with self.assertRaises(state._DigestBypass):
            state._digest_snapshot(Custom())

    def test_failed_computation_is_never_cached(self):
        with mock.patch.object(state, "stable", side_effect=ValueError("failed")):
            with self.assertRaisesRegex(ValueError, "failed"):
                self.digest({"a": 1})
        self.assertFalse(self.cache._entries)
        self.assertEqual(self.cache._retained_bytes, 0)
        self.assertEqual(self.digest({"a": 1}), original({"a": 1}))

    def test_lru_count_and_retained_byte_bounds(self):
        with mock.patch.object(state, "_DIGEST_MAX_ENTRIES", 2):
            for value in ["a", "b", "a", "c"]:
                self.digest(value)
        self.assertEqual(list(self.cache._entries), [b'"a"', b'"c"'])
        self.assertEqual(self.cache._retained_bytes, 6)
        with mock.patch.object(state, "_DIGEST_MAX_RETAINED_BYTES", 4):
            self.digest("d")
        self.assertEqual(list(self.cache._entries), [b'"d"'])
        self.assertEqual(self.cache._retained_bytes, 3)
        with mock.patch.object(state, "_DIGEST_MAX_RETAINED_BYTES", 1):
            self.assertEqual(self.digest("e"), original("e"))
        self.assertFalse(self.cache._entries)
        self.assertEqual(self.cache._retained_bytes, 0)

    def test_parallel_publication_keeps_byte_accounting_consistent(self):
        values = [{"index": i % 12, "values": [i % 3, "text"]} for i in range(96)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            observed = list(pool.map(self.digest, values))
        self.assertEqual(observed, [original(value) for value in values])
        self.assertEqual(len(self.cache._entries), 12)
        self.assertEqual(self.cache._retained_bytes, sum(map(len, self.cache._entries)))

    def test_public_digest_uses_bounded_cache(self):
        with mock.patch.object(state, "_digest_cache", self.cache):
            self.assertEqual(state.digest({"value": 1}), original({"value": 1}))
        self.assertEqual(len(self.cache._entries), 1)


if __name__ == "__main__":
    main()
