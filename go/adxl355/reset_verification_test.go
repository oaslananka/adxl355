package adxl355

import (
	"errors"
	"testing"
)

// glitchingTransport corrupts the shadow registers after the first resets.
type glitchingTransport struct{ glitches, resets int }

func (g *glitchingTransport) ReadRegister(reg byte, length int) ([]byte, error) {
	data := make([]byte, length)
	switch reg {
	case RegDEVID_AD:
		data[0] = DEVID_AD_VALUE
	case RegDEVID_MST:
		data[0] = DEVID_MST_VALUE
	case RegPARTID:
		data[0] = PARTID_VALUE
	case RegRANGE, RegPOWER_CTL:
		data[0] = 0x01
	case nvmShadowReg:
		if g.resets > 0 && g.resets <= g.glitches {
			data[0] = 0xEE
		}
	}
	return data, nil
}

func (g *glitchingTransport) WriteRegister(reg byte, _ []byte) error {
	if reg == RegRESET {
		g.resets++
	}
	return nil
}

func (g *glitchingTransport) DelayMs(uint32) {}

func TestResetVerifiesNvmShadow(t *testing.T) {
	for _, tc := range []struct {
		glitches, resets int
		err              error
	}{{0, 1, nil}, {2, 3, nil}, {9, 5, ErrResetVerify}} {
		bus := &glitchingTransport{glitches: tc.glitches}
		dev := New(bus)
		if _, err := dev.Probe(); err != nil {
			t.Fatal(err)
		}
		if err := dev.Reset(); !errors.Is(err, tc.err) {
			t.Fatalf("glitches=%d: got %v", tc.glitches, err)
		}
		if bus.resets != tc.resets {
			t.Fatalf("glitches=%d: %d resets", tc.glitches, bus.resets)
		}
	}
}
