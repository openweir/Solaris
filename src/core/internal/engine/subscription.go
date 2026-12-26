package engine

import (
	"context"
	"crypto/rand"
	"crypto/subtle"
	"errors"
	"io"
	"net"
	"strconv"
	"strings"
	"time"

	"github.com/metacubex/mihomo/component/dialer"
	"github.com/metacubex/mihomo/component/resolver"
	"github.com/metacubex/mihomo/listener"

	"github.com/Ember-Moth/Solaris/src/core/internal/admission"
	"github.com/Ember-Moth/Solaris/src/core/internal/controlpb"
)

// OpenSubscription supplies one direct socket. Only the owner can request it.
// The UI still performs HTTP, TLS and redirects. Each hop needs a fresh ticket
// for its exact destination. No proxy listener persists between requests.
func (e *Engine) OpenSubscription(host string, port uint32) (*controlpb.OpenSubscriptionResponse, error) {
	if host == "" || len(host) > 253 || strings.ContainsAny(host, "/@?#% \r\n\t\x00") ||
		(strings.Contains(host, ":") && net.ParseIP(host) == nil) || port == 0 || port > 65535 {
		return nil, ErrInvalidArgument
	}
	e.lifecycle.Lock()
	defer e.lifecycle.Unlock()
	if !e.running() || e.subCancel == nil || (e.tunMode != admission.TunNone && !listener.GetTunConf().Enable) {
		return nil, ErrNotRunning
	}
	select {
	case e.subSlots <- struct{}{}:
	default:
		return nil, errors.New("too many subscription retries")
	}
	ln, err := net.ListenTCP("tcp4", &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		<-e.subSlots
		return nil, err
	}
	endpoint := uint32(ln.Addr().(*net.TCPAddr).Port)
	ticket := make([]byte, 64)
	rand.Read(ticket)
	addr := net.JoinHostPort(host, strconv.Itoa(int(port)))
	ctx := e.subContext
	e.subWait.Go(func() {
		defer func() { <-e.subSlots }()
		serveSubscription(ctx, ln, ticket, addr)
	})
	return &controlpb.OpenSubscriptionResponse{LoopbackPort: endpoint, Ticket: ticket}, nil
}

func serveSubscription(parent context.Context, listener *net.TCPListener, ticket []byte, addr string) {
	ctx, cancel := context.WithTimeout(parent, 60*time.Second)
	defer cancel()
	defer context.AfterFunc(ctx, func() { listener.Close() })()
	expiry := time.Now().Add(5 * time.Second)
	listener.SetDeadline(expiry)
	local, err := listener.AcceptTCP()
	listener.Close()
	if err != nil {
		return
	}
	defer local.Close()
	defer context.AfterFunc(ctx, func() { local.Close() })()
	local.SetDeadline(expiry)
	var proof [32]byte
	if _, err := io.ReadFull(local, proof[:]); err != nil || subtle.ConstantTimeCompare(proof[:], ticket[:32]) != 1 {
		return
	}
	// Resolve in the core, not through the system's fake-IP DNS, and use
	// mihomo's outgoing interface without applying the failing proxy rule.
	dialCtx, done := context.WithTimeout(ctx, 15*time.Second)
	remote, err := dialer.DialContext(dialCtx, "tcp", addr, dialer.WithResolver(resolver.DirectHostResolver.Load()))
	done()
	if err != nil {
		return
	}
	defer remote.Close()
	defer context.AfterFunc(ctx, func() { remote.Close() })()
	local.SetDeadline(time.Time{})
	if _, err := local.Write(ticket[32:]); err != nil {
		return
	}
	sent := make(chan struct{})
	go func() {
		defer close(sent)
		_, _ = io.Copy(remote, local)
		remote.Close()
	}()
	_, _ = io.Copy(local, remote)
	local.Close()
	<-sent
}
