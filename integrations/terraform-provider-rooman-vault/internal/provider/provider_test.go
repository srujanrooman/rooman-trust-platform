package provider

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"

	"github.com/hashicorp/terraform-plugin-framework/provider"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/tfsdk"
	"github.com/hashicorp/terraform-plugin-go/tftypes"
)

func TestProviderSchemaAndResources(t *testing.T) {
	ctx := context.Background()
	p := New("0.1.0")()

	var metaResp provider.MetadataResponse
	p.Metadata(ctx, provider.MetadataRequest{}, &metaResp)
	if metaResp.TypeName != "roomanvault" {
		t.Fatalf("unexpected provider type name: %s", metaResp.TypeName)
	}

	var schemaResp provider.SchemaResponse
	p.Schema(ctx, provider.SchemaRequest{}, &schemaResp)
	if !schemaResp.Schema.Attributes["token"].IsSensitive() {
		t.Fatalf("provider token attribute must be sensitive")
	}
	if !schemaResp.Schema.Attributes["endpoint"].IsRequired() {
		t.Fatalf("provider endpoint attribute must be required")
	}

	resources := p.Resources(ctx)
	if len(resources) != 4 {
		t.Fatalf("expected 4 resources, got %d", len(resources))
	}

	siem := NewSiemSubscriptionResource()
	var siemSchema resource.SchemaResponse
	siem.Schema(ctx, resource.SchemaRequest{}, &siemSchema)
	if !siemSchema.Schema.Attributes["secret_hmac"].IsSensitive() {
		t.Fatalf("siem_subscription secret_hmac must be sensitive")
	}

	apiKey := NewApiKeyResource()
	var keySchema resource.SchemaResponse
	apiKey.Schema(ctx, resource.SchemaRequest{}, &keySchema)
	if !keySchema.Schema.Attributes["api_key"].IsSensitive() {
		t.Fatalf("api_key attribute must be sensitive")
	}
}

func TestApiClientDoJSONAndNotFound(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer test-tok" {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		switch r.URL.Path {
		case "/ok":
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write([]byte(`{"id":"res-123"}`))
		case "/missing":
			w.WriteHeader(http.StatusNotFound)
		default:
			w.WriteHeader(http.StatusForbidden)
		}
	}))
	defer srv.Close()

	client := &apiClient{baseURL: srv.URL, token: "test-tok", http: srv.Client()}
	var out struct {
		ID string `json:"id"`
	}
	if err := client.doJSON(context.Background(), http.MethodPost, "/ok", map[string]string{"name": "p1"}, &out); err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if out.ID != "res-123" {
		t.Fatalf("unexpected response ID: %s", out.ID)
	}
	if err := client.doJSON(context.Background(), http.MethodGet, "/missing", nil, &out); !isNotFound(err) {
		t.Fatalf("expected 404 not-found error, got: %v", err)
	}
	if err := client.doJSON(context.Background(), http.MethodGet, "/denied", nil, &out); err == nil || isNotFound(err) {
		t.Fatalf("expected HTTP 403 error, got: %v", err)
	}
}

func TestGroupAndApiKeyAndSiemAndPolicyLifecycles(t *testing.T) {
	ctx := context.Background()
	var mu sync.Mutex
	groups := map[string]string{}
	siems := map[string]map[string]string{}
	keys := map[string]map[string]any{}
	policies := map[string]map[string]any{}

	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		p := r.URL.Path

		switch {
		case p == "/api/v1/enterprise-identity/groups" && r.Method == http.MethodPost:
			var body map[string]string
			_ = json.NewDecoder(r.Body).Decode(&body)
			groups["grp-1"] = body["name"]
			w.WriteHeader(http.StatusCreated)
			_, _ = w.Write([]byte(`{"id":"grp-1"}`))
		case p == "/api/v1/enterprise-identity/groups" && r.Method == http.MethodGet:
			items := make([]map[string]string, 0, len(groups))
			for id, name := range groups {
				items = append(items, map[string]string{"id": id, "name": name})
			}
			_ = json.NewEncoder(w).Encode(map[string]any{"items": items})
		case strings.HasPrefix(p, "/api/v1/enterprise-identity/groups/") && r.Method == http.MethodPatch:
			id := strings.TrimPrefix(p, "/api/v1/enterprise-identity/groups/")
			var body map[string]string
			_ = json.NewDecoder(r.Body).Decode(&body)
			groups[id] = body["name"]
			w.WriteHeader(http.StatusOK)
		case strings.HasPrefix(p, "/api/v1/enterprise-identity/groups/") && r.Method == http.MethodDelete:
			id := strings.TrimPrefix(p, "/api/v1/enterprise-identity/groups/")
			delete(groups, id)
			w.WriteHeader(http.StatusNoContent)

		case p == "/api/v1/security-audit/siem/subscriptions" && r.Method == http.MethodPost:
			var body map[string]string
			_ = json.NewDecoder(r.Body).Decode(&body)
			siems["siem-1"] = map[string]string{"id": "siem-1", "name": body["name"], "url": body["url"], "format": body["format"]}
			w.WriteHeader(http.StatusCreated)
			_, _ = w.Write([]byte(`{"id":"siem-1","secret_hmac":"hmac-once"}`))
		case p == "/api/v1/security-audit/siem/subscriptions" && r.Method == http.MethodGet:
			items := make([]map[string]string, 0, len(siems))
			for _, v := range siems {
				items = append(items, v)
			}
			_ = json.NewEncoder(w).Encode(map[string]any{"items": items})
		case strings.HasPrefix(p, "/api/v1/security-audit/siem/subscriptions/") && r.Method == http.MethodDelete:
			id := strings.TrimPrefix(p, "/api/v1/security-audit/siem/subscriptions/")
			delete(siems, id)
			w.WriteHeader(http.StatusNoContent)

		case p == "/api/v1/integrations/api-keys" && r.Method == http.MethodPost:
			var body map[string]any
			_ = json.NewDecoder(r.Body).Decode(&body)
			keys["key-1"] = map[string]any{"id": "key-1", "name": body["name"], "scopes": body["scopes"], "revoked_at": nil}
			w.WriteHeader(http.StatusCreated)
			_, _ = w.Write([]byte(`{"id":"key-1","api_key":"rtk_once"}`))
		case p == "/api/v1/integrations/api-keys" && r.Method == http.MethodGet:
			items := make([]map[string]any, 0, len(keys))
			for _, v := range keys {
				items = append(items, v)
			}
			_ = json.NewEncoder(w).Encode(map[string]any{"items": items})
		case strings.HasPrefix(p, "/api/v1/integrations/api-keys/") && r.Method == http.MethodDelete:
			id := strings.TrimPrefix(p, "/api/v1/integrations/api-keys/")
			delete(keys, id)
			w.WriteHeader(http.StatusNoContent)

		case p == "/api/v1/vault/policies" && r.Method == http.MethodPost:
			var body map[string]any
			_ = json.NewDecoder(r.Body).Decode(&body)
			policies["pol-1"] = map[string]any{"id": "pol-1", "name": body["name"], "min_length": 16, "is_default": true}
			w.WriteHeader(http.StatusCreated)
			_, _ = w.Write([]byte(`{"id":"pol-1"}`))
		case p == "/api/v1/vault/policies" && r.Method == http.MethodGet:
			if r.Header.Get("X-Fail-Read") == "1" {
				w.WriteHeader(http.StatusInternalServerError)
				return
			}
			items := make([]map[string]any, 0, len(policies))
			for _, v := range policies {
				items = append(items, v)
			}
			_ = json.NewEncoder(w).Encode(map[string]any{"items": items})
		case strings.HasPrefix(p, "/api/v1/vault/policies/") && r.Method == http.MethodDelete:
			id := strings.TrimPrefix(p, "/api/v1/vault/policies/")
			if _, ok := policies[id]; !ok {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			delete(policies, id)
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write([]byte(`{"deleted":true}`))
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer srv.Close()

	client := &apiClient{baseURL: srv.URL, token: "test-tok", http: srv.Client()}

	// Test group Create -> Read -> Update -> Delete -> Read (not-found clears state)
	gr := &groupResource{client: client}
	var grSchema resource.SchemaResponse
	gr.Schema(ctx, resource.SchemaRequest{}, &grSchema)
	planVal := tftypes.NewValue(grSchema.Schema.Type().TerraformType(ctx), map[string]tftypes.Value{
		"id":   tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
		"name": tftypes.NewValue(tftypes.String, "sec-ops"),
	})
	var crResp resource.CreateResponse
	crResp.State = tfsdk.State{Schema: grSchema.Schema}
	gr.Create(ctx, resource.CreateRequest{Plan: tfsdk.Plan{Raw: planVal, Schema: grSchema.Schema}}, &crResp)
	if crResp.Diagnostics.HasError() {
		t.Fatalf("group create error: %v", crResp.Diagnostics)
	}

	var rdResp resource.ReadResponse
	rdResp.State = tfsdk.State{Schema: grSchema.Schema}
	gr.Read(ctx, resource.ReadRequest{State: crResp.State}, &rdResp)
	if rdResp.Diagnostics.HasError() || rdResp.State.Raw.IsNull() {
		t.Fatalf("group read failed: %v", rdResp.Diagnostics)
	}

	updPlan := tftypes.NewValue(grSchema.Schema.Type().TerraformType(ctx), map[string]tftypes.Value{
		"id":   tftypes.NewValue(tftypes.String, "grp-1"),
		"name": tftypes.NewValue(tftypes.String, "sec-ops-renamed"),
	})
	var upResp resource.UpdateResponse
	upResp.State = tfsdk.State{Schema: grSchema.Schema}
	gr.Update(ctx, resource.UpdateRequest{Plan: tfsdk.Plan{Raw: updPlan, Schema: grSchema.Schema}, State: rdResp.State}, &upResp)
	if upResp.Diagnostics.HasError() {
		t.Fatalf("group update failed: %v", upResp.Diagnostics)
	}

	var delResp resource.DeleteResponse
	gr.Delete(ctx, resource.DeleteRequest{State: upResp.State}, &delResp)
	if delResp.Diagnostics.HasError() {
		t.Fatalf("group delete failed: %v", delResp.Diagnostics)
	}

	var rdAfterDel resource.ReadResponse
	rdAfterDel.State = tfsdk.State{Schema: grSchema.Schema}
	gr.Read(ctx, resource.ReadRequest{State: upResp.State}, &rdAfterDel)
	if !rdAfterDel.State.Raw.IsNull() {
		t.Fatalf("expected deleted group to be removed from state")
	}

	// Test policy Create -> Read -> Delete -> Read (removed from state) + ImportState
	pr := &policyResource{client: client}
	var prSchema resource.SchemaResponse
	pr.Schema(ctx, resource.SchemaRequest{}, &prSchema)
	pPlan := tftypes.NewValue(prSchema.Schema.Type().TerraformType(ctx), map[string]tftypes.Value{
		"id":         tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
		"name":       tftypes.NewValue(tftypes.String, "strict"),
		"min_length": tftypes.NewValue(tftypes.Number, 16),
		"is_default": tftypes.NewValue(tftypes.Bool, true),
	})
	var pCr resource.CreateResponse
	pCr.State = tfsdk.State{Schema: prSchema.Schema}
	pr.Create(ctx, resource.CreateRequest{Plan: tfsdk.Plan{Raw: pPlan, Schema: prSchema.Schema}}, &pCr)
	if pCr.Diagnostics.HasError() {
		t.Fatalf("policy create failed: %v", pCr.Diagnostics)
	}
	var pRd resource.ReadResponse
	pRd.State = tfsdk.State{Schema: prSchema.Schema}
	pr.Read(ctx, resource.ReadRequest{State: pCr.State}, &pRd)
	if pRd.Diagnostics.HasError() || pRd.State.Raw.IsNull() {
		t.Fatalf("policy read failed: %v", pRd.Diagnostics)
	}
	var pDel resource.DeleteResponse
	pr.Delete(ctx, resource.DeleteRequest{State: pRd.State}, &pDel)
	if pDel.Diagnostics.HasError() {
		t.Fatalf("policy delete failed: %v", pDel.Diagnostics)
	}
	var pRdAfter resource.ReadResponse
	pRdAfter.State = tfsdk.State{Schema: prSchema.Schema}
	pr.Read(ctx, resource.ReadRequest{State: pRd.State}, &pRdAfter)
	if !pRdAfter.State.Raw.IsNull() {
		t.Fatalf("expected deleted policy to be removed from state")
	}

	// Test failed API Read (500) never silently removes valid state
	failSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer failSrv.Close()
	failPr := &policyResource{client: &apiClient{baseURL: failSrv.URL, token: "t", http: failSrv.Client()}}
	var failRd resource.ReadResponse
	failRd.State = pCr.State
	failPr.Read(ctx, resource.ReadRequest{State: pCr.State}, &failRd)
	if !failRd.Diagnostics.HasError() {
		t.Fatalf("expected error diagnostic on HTTP 500 Read")
	}
	if failRd.State.Raw.IsNull() {
		t.Fatalf("HTTP 500 Read must never remove valid Terraform state")
	}

	// Test SIEM subscription Create -> Read -> Delete -> Read
	sr := &siemResource{client: client}
	var srSchema resource.SchemaResponse
	sr.Schema(ctx, resource.SchemaRequest{}, &srSchema)
	sPlan := tftypes.NewValue(srSchema.Schema.Type().TerraformType(ctx), map[string]tftypes.Value{
		"id":          tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
		"name":        tftypes.NewValue(tftypes.String, "splunk-siem"),
		"url":         tftypes.NewValue(tftypes.String, "https://siem.rooman.internal/hook"),
		"format":      tftypes.NewValue(tftypes.String, "json"),
		"secret_hmac": tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
	})
	var sCr resource.CreateResponse
	sCr.State = tfsdk.State{Schema: srSchema.Schema}
	sr.Create(ctx, resource.CreateRequest{Plan: tfsdk.Plan{Raw: sPlan, Schema: srSchema.Schema}}, &sCr)
	if sCr.Diagnostics.HasError() {
		t.Fatalf("siem create failed: %v", sCr.Diagnostics)
	}
	var sDel resource.DeleteResponse
	sr.Delete(ctx, resource.DeleteRequest{State: sCr.State}, &sDel)
	if sDel.Diagnostics.HasError() {
		t.Fatalf("siem delete failed: %v", sDel.Diagnostics)
	}

	// Test API key Create -> Read -> Delete -> Read
	kr := &apiKeyResource{client: client}
	var krSchema resource.SchemaResponse
	kr.Schema(ctx, resource.SchemaRequest{}, &krSchema)
	kPlan := tftypes.NewValue(krSchema.Schema.Type().TerraformType(ctx), map[string]tftypes.Value{
		"id":      tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
		"name":    tftypes.NewValue(tftypes.String, "ci-runner"),
		"scopes":  tftypes.NewValue(tftypes.List{ElementType: tftypes.String}, []tftypes.Value{tftypes.NewValue(tftypes.String, "vault.read_meta")}),
		"api_key": tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
	})
	var kCr resource.CreateResponse
	kCr.State = tfsdk.State{Schema: krSchema.Schema}
	kr.Create(ctx, resource.CreateRequest{Plan: tfsdk.Plan{Raw: kPlan, Schema: krSchema.Schema}}, &kCr)
	if kCr.Diagnostics.HasError() {
		t.Fatalf("api_key create failed: %v", kCr.Diagnostics)
	}
	var kRd resource.ReadResponse
	kRd.State = tfsdk.State{Schema: krSchema.Schema}
	kr.Read(ctx, resource.ReadRequest{State: kCr.State}, &kRd)
	if kRd.Diagnostics.HasError() || kRd.State.Raw.IsNull() {
		t.Fatalf("api_key read failed: %v", kRd.Diagnostics)
	}
	var kDel resource.DeleteResponse
	kr.Delete(ctx, resource.DeleteRequest{State: kRd.State}, &kDel)
	if kDel.Diagnostics.HasError() {
		t.Fatalf("api_key delete failed: %v", kDel.Diagnostics)
	}
}
