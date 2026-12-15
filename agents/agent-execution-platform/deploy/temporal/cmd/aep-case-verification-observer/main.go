// The installed observer is launched only through the private Case owner.
package main

import (
	"os"

	"github.com/nebius/nebius-ps-services/agents/agent-execution-platform/deploy/temporal/internal/caseverification"
)

func run(args []string) int {
	if len(args) != 0 || caseverification.Run() != nil {
		return 1
	}
	return 0
}

func main() { os.Exit(run(os.Args[1:])) }
