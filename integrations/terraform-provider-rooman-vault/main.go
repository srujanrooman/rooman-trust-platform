package main

import (
	"context"
	"flag"
	"log"

	"github.com/hashicorp/terraform-plugin-framework/providerserver"
	"github.com/rooman-trust/terraform-provider-rooman-vault/internal/provider"
)

func main() {
	var debug bool
	flag.BoolVar(&debug, "debug", false, "set to true to run the provider with support for debuggers")
	flag.Parse()

	opts := providerserver.ServeOpts{
		Address: "registry.terraform.io/rooman-trust/roomanvault",
		Debug:   debug,
	}
	if err := providerserver.Serve(context.Background(), provider.New("0.1.0"), opts); err != nil {
		log.Fatal(err.Error())
	}
}
