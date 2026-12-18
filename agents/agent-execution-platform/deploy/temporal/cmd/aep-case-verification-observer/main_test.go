package main

import "testing"

func TestNoCallerOverrides(t *testing.T) {
	for _, arg := range []string{"--endpoint", "--report", "--config", "--executable", "--help"} {
		if run([]string{arg}) == 0 {
			t.Fatal("accepted argument")
		}
	}
}
