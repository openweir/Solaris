package engine

import (
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"testing"
	"time"

	"github.com/Ember-Moth/Solaris/src/core/internal/admission"
	"github.com/Ember-Moth/Solaris/src/core/internal/porttest"
)

func TestSubscriptionSocketLifetime(t *testing.T) {
	e := openEngine(t, admission.TunNone)
	if _, err := e.OpenSubscription("localhost", 80); !errors.Is(err, ErrNotRunning) {
		t.Fatalf("stopped: %v", err)
	}
	if _, err := e.Start(directProfile(porttest.Free(t), target(t).URL)); err != nil {
		t.Fatal(err)
	}
	for _, host := range []string{"", "http://host/path", "user@host", "host:80"} {
		if _, err := e.OpenSubscription(host, 80); !errors.Is(err, ErrInvalidArgument) {
			t.Fatalf("invalid host %q: %v", host, err)
		}
	}
	endpoint, err := net.ListenTCP("tcp4", &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	defer endpoint.Close()
	port := uint32(endpoint.Addr().(*net.TCPAddr).Port)
	open := func() (net.Conn, []byte) {
		t.Helper()
		socket, err := e.OpenSubscription("127.0.0.1", port)
		if err != nil {
			t.Fatal(err)
		}
		conn, err := net.DialTimeout("tcp", fmt.Sprintf("127.0.0.1:%d", socket.LoopbackPort), time.Second)
		if err != nil {
			t.Fatal(err)
		}
		conn.SetDeadline(time.Now().Add(3 * time.Second))
		t.Cleanup(func() { conn.Close() })
		return conn, append([]byte(nil), socket.Ticket...)
	}
	wrong, ticket := open()
	ticket[0] ^= 1
	if _, err := wrong.Write(ticket[:32]); err != nil {
		t.Fatal(err)
	}
	if _, err := wrong.Read(make([]byte, 1)); !errors.Is(err, io.EOF) {
		t.Fatalf("invalid ticket: %v", err)
	}
	endpoint.SetDeadline(time.Now().Add(100 * time.Millisecond))
	if conn, err := endpoint.Accept(); err == nil {
		conn.Close()
		t.Fatal("dialled before authenticating")
	}
	good, ticket := open()
	if _, err := good.Write(ticket[:32]); err != nil {
		t.Fatal(err)
	}
	proof := make([]byte, 32)
	if _, err := io.ReadFull(good, proof); err != nil || string(proof) != string(ticket[32:]) {
		t.Fatalf("missing endpoint proof: %v", err)
	}
	pending, _ := open()
	for i := 2; i < cap(e.subSlots); i++ {
		if _, err := e.OpenSubscription("127.0.0.1", port); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := e.OpenSubscription("127.0.0.1", port); err == nil {
		t.Fatal("unbounded listeners")
	}
	if err := e.Stop(); err != nil {
		t.Fatal(err)
	}
	if _, err := good.Read(make([]byte, 1)); !errors.Is(err, io.EOF) {
		t.Fatalf("socket still open: %v", err)
	}
	// Stop may close the listener before it accepts this one, and the system then resets the
	// connection instead of ending it: closed either way, unless the read runs into its deadline.
	if _, err := pending.Read(make([]byte, 1)); err == nil || errors.Is(err, os.ErrDeadlineExceeded) {
		t.Fatalf("unauthenticated socket still open: %v", err)
	}
	if n := len(e.subSlots); n != 0 {
		t.Fatalf("%d retries survived Stop", n)
	}
}
