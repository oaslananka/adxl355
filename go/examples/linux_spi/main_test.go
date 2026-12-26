//go:build linux

package main

import (
	"math"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestParseOptionsUsesBoundedDefaults(t *testing.T) {
	config, err := parseOptions(nil)
	if err != nil {
		t.Fatalf("parseOptions failed: %v", err)
	}
	if config.bus != 0 || config.device != 0 || config.speedHz != 1_000_000 || config.samples != 8 || config.timeout != 10*time.Second {
		t.Fatalf("unexpected defaults: %+v", config)
	}
}

func TestParseOptionsRejectsUnsafeBounds(t *testing.T) {
	cases := []struct {
		args []string
		want string
	}{
		{[]string{"-samples", "0"}, "samples must be in 1..256"},
		{[]string{"-samples", "257"}, "samples must be in 1..256"},
		{[]string{"-timeout", "0s"}, "timeout must be greater than zero and at most one minute"},
		{[]string{"-timeout", "61s"}, "timeout must be greater than zero and at most one minute"},
		{[]string{"extra"}, "unexpected positional arguments"},
	}
	if strconv.IntSize == 64 {
		cases = append(cases, struct {
			args []string
			want string
		}{[]string{"-speed-hz", strconv.FormatUint(uint64(math.MaxUint32)+1, 10)}, "speed-hz must fit in uint32"})
	}
	for _, tc := range cases {
		_, err := parseOptions(tc.args)
		if err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Fatalf("parseOptions(%v) error = %v, want containing %q", tc.args, err, tc.want)
		}
	}
}
