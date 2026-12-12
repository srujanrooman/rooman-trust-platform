package provider

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"time"

	"github.com/hashicorp/terraform-plugin-framework/datasource"
	"github.com/hashicorp/terraform-plugin-framework/path"
	"github.com/hashicorp/terraform-plugin-framework/provider"
	"github.com/hashicorp/terraform-plugin-framework/provider/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	rschema "github.com/hashicorp/terraform-plugin-framework/resource/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/boolplanmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/int64planmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/listplanmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/planmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/stringplanmodifier"
	"github.com/hashicorp/terraform-plugin-framework/types"
)

type RoomanVaultProvider struct{ version string }

func New(version string) func() provider.Provider {
	return func() provider.Provider { return &RoomanVaultProvider{version: version} }
}

type providerModel struct {
	Endpoint types.String `tfsdk:"endpoint"`
	Token    types.String `tfsdk:"token"`
}

type apiError struct {
	StatusCode int
	Method     string
	Path       string
}

func (e *apiError) Error() string {
	return fmt.Sprintf("rooman-trust API %s %s returned HTTP %d", e.Method, e.Path, e.StatusCode)
}

func isNotFound(err error) bool {
	var ae *apiError
	return errors.As(err, &ae) && ae.StatusCode == http.StatusNotFound
}

type apiClient struct {
	baseURL string
	token   string
	http    *http.Client
}

func (c *apiClient) doJSON(ctx context.Context, method, reqPath string, body any, out any) error {
	var buf bytes.Buffer
	if body != nil {
		if err := json.NewEncoder(&buf).Encode(body); err != nil {
			return err
		}
	}
	req, err := http.NewRequestWithContext(ctx, method, c.baseURL+reqPath, &buf)
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", "Bearer "+c.token)
	req.Header.Set("Content-Type", "application/json")
	resp, err := c.http.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 400 {
		return &apiError{StatusCode: resp.StatusCode, Method: method, Path: reqPath}
	}
	if out != nil && resp.StatusCode != http.StatusNoContent {
		return json.NewDecoder(resp.Body).Decode(out)
	}
	return nil
}

func (p *RoomanVaultProvider) Metadata(_ context.Context, _ provider.MetadataRequest, resp *provider.MetadataResponse) {
	resp.TypeName = "roomanvault"
	resp.Version = p.version
}

func (p *RoomanVaultProvider) Schema(_ context.Context, _ provider.SchemaRequest, resp *provider.SchemaResponse) {
	resp.Schema = schema.Schema{
		Attributes: map[string]schema.Attribute{
			"endpoint": schema.StringAttribute{Required: true, Description: "Rooman Trust API base URL"},
			"token":    schema.StringAttribute{Optional: true, Sensitive: true, Description: "Bearer token (or ROOMAN_VAULT_TOKEN env)"},
		},
	}
}

func (p *RoomanVaultProvider) Configure(ctx context.Context, req provider.ConfigureRequest, resp *provider.ConfigureResponse) {
	var cfg providerModel
	resp.Diagnostics.Append(req.Config.Get(ctx, &cfg)...)
	if resp.Diagnostics.HasError() {
		return
	}
	tok := os.Getenv("ROOMAN_VAULT_TOKEN")
	if !cfg.Token.IsNull() && cfg.Token.ValueString() != "" {
		tok = cfg.Token.ValueString()
	}
	client := &apiClient{
		baseURL: cfg.Endpoint.ValueString(),
		token:   tok,
		http:    &http.Client{Timeout: 15 * time.Second},
	}
	resp.DataSourceData = client
	resp.ResourceData = client
}

func (p *RoomanVaultProvider) Resources(_ context.Context) []func() resource.Resource {
	return []func() resource.Resource{
		NewPolicyResource,
		NewGroupResource,
		NewSiemSubscriptionResource,
		NewApiKeyResource,
	}
}

func (p *RoomanVaultProvider) DataSources(_ context.Context) []func() datasource.DataSource {
	return nil
}

// --- 1. roomanvault_policy ---

var _ resource.ResourceWithImportState = &policyResource{}

type policyResource struct{ client *apiClient }
type policyModel struct {
	ID        types.String `tfsdk:"id"`
	Name      types.String `tfsdk:"name"`
	MinLength types.Int64  `tfsdk:"min_length"`
	IsDefault types.Bool   `tfsdk:"is_default"`
}

func NewPolicyResource() resource.Resource { return &policyResource{} }
func (r *policyResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_policy"
}
func (r *policyResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = rschema.Schema{
		Attributes: map[string]rschema.Attribute{
			"id": rschema.StringAttribute{
				Computed:      true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.UseStateForUnknown()},
			},
			"name": rschema.StringAttribute{
				Required:      true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.RequiresReplace()},
			},
			"min_length": rschema.Int64Attribute{
				Optional:      true,
				PlanModifiers: []planmodifier.Int64{int64planmodifier.RequiresReplace()},
			},
			"is_default": rschema.BoolAttribute{
				Optional:      true,
				PlanModifiers: []planmodifier.Bool{boolplanmodifier.RequiresReplace()},
			},
		},
	}
}
func (r *policyResource) Configure(_ context.Context, req resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if req.ProviderData != nil {
		r.client = req.ProviderData.(*apiClient)
	}
}
func (r *policyResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var plan policyModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	if resp.Diagnostics.HasError() {
		return
	}
	var out struct{ ID string `json:"id"` }
	err := r.client.doJSON(ctx, http.MethodPost, "/api/v1/vault/policies", map[string]any{
		"name": plan.Name.ValueString(), "min_length": plan.MinLength.ValueInt64(), "is_default": plan.IsDefault.ValueBool(),
	}, &out)
	if err != nil {
		resp.Diagnostics.AddError("Create policy failed", err.Error())
		return
	}
	plan.ID = types.StringValue(out.ID)
	resp.Diagnostics.Append(resp.State.Set(ctx, plan)...)
}
func (r *policyResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var state policyModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}
	var list struct {
		Items []struct {
			ID        string `json:"id"`
			Name      string `json:"name"`
			MinLength int64  `json:"min_length"`
			IsDefault bool   `json:"is_default"`
		} `json:"items"`
	}
	if err := r.client.doJSON(ctx, http.MethodGet, "/api/v1/vault/policies", nil, &list); err != nil {
		if isNotFound(err) {
			resp.State.RemoveResource(ctx)
			return
		}
		resp.Diagnostics.AddError("Read policy failed", err.Error())
		return
	}
	for _, it := range list.Items {
		if it.ID == state.ID.ValueString() {
			state.Name = types.StringValue(it.Name)
			state.MinLength = types.Int64Value(it.MinLength)
			state.IsDefault = types.BoolValue(it.IsDefault)
			resp.Diagnostics.Append(resp.State.Set(ctx, &state)...)
			return
		}
	}
	resp.State.RemoveResource(ctx)
}
func (r *policyResource) Update(_ context.Context, _ resource.UpdateRequest, resp *resource.UpdateResponse) {
	resp.Diagnostics.AddError("Update not supported", "roomanvault_policy attributes require replacement; backend has no PATCH /api/v1/vault/policies/{id}")
}
func (r *policyResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var state policyModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.client.doJSON(ctx, http.MethodDelete, "/api/v1/vault/policies/"+state.ID.ValueString(), nil, nil); err != nil && !isNotFound(err) {
		resp.Diagnostics.AddError("Delete policy failed", err.Error())
	}
}
func (r *policyResource) ImportState(ctx context.Context, req resource.ImportStateRequest, resp *resource.ImportStateResponse) {
	resource.ImportStatePassthroughID(ctx, path.Root("id"), req, resp)
}

// --- 2. roomanvault_group ---

var _ resource.ResourceWithImportState = &groupResource{}

type groupResource struct{ client *apiClient }
type groupModel struct {
	ID   types.String `tfsdk:"id"`
	Name types.String `tfsdk:"name"`
}

func NewGroupResource() resource.Resource { return &groupResource{} }
func (r *groupResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_group"
}
func (r *groupResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = rschema.Schema{
		Attributes: map[string]rschema.Attribute{
			"id": rschema.StringAttribute{
				Computed:      true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.UseStateForUnknown()},
			},
			"name": rschema.StringAttribute{Required: true},
		},
	}
}
func (r *groupResource) Configure(_ context.Context, req resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if req.ProviderData != nil {
		r.client = req.ProviderData.(*apiClient)
	}
}
func (r *groupResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var plan groupModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	if resp.Diagnostics.HasError() {
		return
	}
	var out struct{ ID string `json:"id"` }
	if err := r.client.doJSON(ctx, http.MethodPost, "/api/v1/enterprise-identity/groups", map[string]any{
		"name": plan.Name.ValueString(),
	}, &out); err != nil {
		resp.Diagnostics.AddError("Create group failed", err.Error())
		return
	}
	plan.ID = types.StringValue(out.ID)
	resp.Diagnostics.Append(resp.State.Set(ctx, plan)...)
}
func (r *groupResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var state groupModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}
	var list struct {
		Items []struct {
			ID   string `json:"id"`
			Name string `json:"name"`
		} `json:"items"`
	}
	if err := r.client.doJSON(ctx, http.MethodGet, "/api/v1/enterprise-identity/groups", nil, &list); err != nil {
		if isNotFound(err) {
			resp.State.RemoveResource(ctx)
			return
		}
		resp.Diagnostics.AddError("Read group failed", err.Error())
		return
	}
	for _, it := range list.Items {
		if it.ID == state.ID.ValueString() {
			state.Name = types.StringValue(it.Name)
			resp.Diagnostics.Append(resp.State.Set(ctx, &state)...)
			return
		}
	}
	resp.State.RemoveResource(ctx)
}
func (r *groupResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	var plan groupModel
	var state groupModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.client.doJSON(ctx, http.MethodPatch, "/api/v1/enterprise-identity/groups/"+state.ID.ValueString(), map[string]any{
		"name": plan.Name.ValueString(),
	}, nil); err != nil {
		resp.Diagnostics.AddError("Update group failed", err.Error())
		return
	}
	plan.ID = state.ID
	resp.Diagnostics.Append(resp.State.Set(ctx, plan)...)
}
func (r *groupResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var state groupModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.client.doJSON(ctx, http.MethodDelete, "/api/v1/enterprise-identity/groups/"+state.ID.ValueString(), nil, nil); err != nil && !isNotFound(err) {
		resp.Diagnostics.AddError("Delete group failed", err.Error())
	}
}
func (r *groupResource) ImportState(ctx context.Context, req resource.ImportStateRequest, resp *resource.ImportStateResponse) {
	resource.ImportStatePassthroughID(ctx, path.Root("id"), req, resp)
}

// --- 3. roomanvault_siem_subscription ---

var _ resource.ResourceWithImportState = &siemResource{}

type siemResource struct{ client *apiClient }
type siemModel struct {
	ID         types.String `tfsdk:"id"`
	Name       types.String `tfsdk:"name"`
	URL        types.String `tfsdk:"url"`
	Format     types.String `tfsdk:"format"`
	SecretHMAC types.String `tfsdk:"secret_hmac"`
}

func NewSiemSubscriptionResource() resource.Resource { return &siemResource{} }
func (r *siemResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_siem_subscription"
}
func (r *siemResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = rschema.Schema{
		Attributes: map[string]rschema.Attribute{
			"id": rschema.StringAttribute{
				Computed:      true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.UseStateForUnknown()},
			},
			"name": rschema.StringAttribute{
				Required:      true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.RequiresReplace()},
			},
			"url": rschema.StringAttribute{
				Required:      true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.RequiresReplace()},
			},
			"format": rschema.StringAttribute{
				Optional:      true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.RequiresReplace()},
			},
			"secret_hmac": rschema.StringAttribute{
				Computed:      true,
				Sensitive:     true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.UseStateForUnknown()},
			},
		},
	}
}
func (r *siemResource) Configure(_ context.Context, req resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if req.ProviderData != nil {
		r.client = req.ProviderData.(*apiClient)
	}
}
func (r *siemResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var plan siemModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	if resp.Diagnostics.HasError() {
		return
	}
	var out struct {
		ID         string `json:"id"`
		SecretHMAC string `json:"secret_hmac"`
	}
	if err := r.client.doJSON(ctx, http.MethodPost, "/api/v1/security-audit/siem/subscriptions", map[string]any{
		"name": plan.Name.ValueString(), "url": plan.URL.ValueString(), "format": plan.Format.ValueString(),
	}, &out); err != nil {
		resp.Diagnostics.AddError("Create SIEM subscription failed", err.Error())
		return
	}
	plan.ID = types.StringValue(out.ID)
	plan.SecretHMAC = types.StringValue(out.SecretHMAC)
	resp.Diagnostics.Append(resp.State.Set(ctx, plan)...)
}
func (r *siemResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var state siemModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}
	var list struct {
		Items []struct {
			ID     string `json:"id"`
			Name   string `json:"name"`
			URL    string `json:"url"`
			Format string `json:"format"`
		} `json:"items"`
	}
	if err := r.client.doJSON(ctx, http.MethodGet, "/api/v1/security-audit/siem/subscriptions", nil, &list); err != nil {
		if isNotFound(err) {
			resp.State.RemoveResource(ctx)
			return
		}
		resp.Diagnostics.AddError("Read SIEM subscription failed", err.Error())
		return
	}
	for _, it := range list.Items {
		if it.ID == state.ID.ValueString() {
			state.Name = types.StringValue(it.Name)
			state.URL = types.StringValue(it.URL)
			if it.Format != "" {
				state.Format = types.StringValue(it.Format)
			}
			resp.Diagnostics.Append(resp.State.Set(ctx, &state)...)
			return
		}
	}
	resp.State.RemoveResource(ctx)
}
func (r *siemResource) Update(_ context.Context, _ resource.UpdateRequest, resp *resource.UpdateResponse) {
	resp.Diagnostics.AddError("Update not supported", "roomanvault_siem_subscription attributes require replacement")
}
func (r *siemResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var state siemModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.client.doJSON(ctx, http.MethodDelete, "/api/v1/security-audit/siem/subscriptions/"+state.ID.ValueString(), nil, nil); err != nil && !isNotFound(err) {
		resp.Diagnostics.AddError("Delete SIEM subscription failed", err.Error())
	}
}
func (r *siemResource) ImportState(ctx context.Context, req resource.ImportStateRequest, resp *resource.ImportStateResponse) {
	resource.ImportStatePassthroughID(ctx, path.Root("id"), req, resp)
}

// --- 4. roomanvault_api_key ---

var _ resource.ResourceWithImportState = &apiKeyResource{}

type apiKeyResource struct{ client *apiClient }
type apiKeyModel struct {
	ID     types.String `tfsdk:"id"`
	Name   types.String `tfsdk:"name"`
	Scopes types.List   `tfsdk:"scopes"`
	ApiKey types.String `tfsdk:"api_key"`
}

func NewApiKeyResource() resource.Resource { return &apiKeyResource{} }
func (r *apiKeyResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_api_key"
}
func (r *apiKeyResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = rschema.Schema{
		Attributes: map[string]rschema.Attribute{
			"id": rschema.StringAttribute{
				Computed:      true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.UseStateForUnknown()},
			},
			"name": rschema.StringAttribute{
				Required:      true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.RequiresReplace()},
			},
			"scopes": rschema.ListAttribute{
				ElementType:   types.StringType,
				Required:      true,
				PlanModifiers: []planmodifier.List{listplanmodifier.RequiresReplace()},
			},
			"api_key": rschema.StringAttribute{
				Computed:      true,
				Sensitive:     true,
				PlanModifiers: []planmodifier.String{stringplanmodifier.UseStateForUnknown()},
			},
		},
	}
}
func (r *apiKeyResource) Configure(_ context.Context, req resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if req.ProviderData != nil {
		r.client = req.ProviderData.(*apiClient)
	}
}
func (r *apiKeyResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var plan apiKeyModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	if resp.Diagnostics.HasError() {
		return
	}
	var scopes []string
	resp.Diagnostics.Append(plan.Scopes.ElementsAs(ctx, &scopes, false)...)
	if resp.Diagnostics.HasError() {
		return
	}
	var out struct {
		ID     string `json:"id"`
		ApiKey string `json:"api_key"`
	}
	if err := r.client.doJSON(ctx, http.MethodPost, "/api/v1/integrations/api-keys", map[string]any{
		"name": plan.Name.ValueString(), "scopes": scopes,
	}, &out); err != nil {
		resp.Diagnostics.AddError("Create API key failed", err.Error())
		return
	}
	plan.ID = types.StringValue(out.ID)
	plan.ApiKey = types.StringValue(out.ApiKey)
	resp.Diagnostics.Append(resp.State.Set(ctx, plan)...)
}
func (r *apiKeyResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var state apiKeyModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}
	var list struct {
		Items []struct {
			ID        string   `json:"id"`
			Name      string   `json:"name"`
			Scopes    []string `json:"scopes"`
			RevokedAt *string  `json:"revoked_at"`
		} `json:"items"`
	}
	if err := r.client.doJSON(ctx, http.MethodGet, "/api/v1/integrations/api-keys", nil, &list); err != nil {
		if isNotFound(err) {
			resp.State.RemoveResource(ctx)
			return
		}
		resp.Diagnostics.AddError("Read API key failed", err.Error())
		return
	}
	for _, it := range list.Items {
		if it.ID == state.ID.ValueString() && it.RevokedAt == nil {
			state.Name = types.StringValue(it.Name)
			scList, diags := types.ListValueFrom(ctx, types.StringType, it.Scopes)
			resp.Diagnostics.Append(diags...)
			state.Scopes = scList
			resp.Diagnostics.Append(resp.State.Set(ctx, &state)...)
			return
		}
	}
	resp.State.RemoveResource(ctx)
}
func (r *apiKeyResource) Update(_ context.Context, _ resource.UpdateRequest, resp *resource.UpdateResponse) {
	resp.Diagnostics.AddError("Update not supported", "roomanvault_api_key attributes require replacement")
}
func (r *apiKeyResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var state apiKeyModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.client.doJSON(ctx, http.MethodDelete, "/api/v1/integrations/api-keys/"+state.ID.ValueString(), nil, nil); err != nil && !isNotFound(err) {
		resp.Diagnostics.AddError("Delete API key failed", err.Error())
	}
}
func (r *apiKeyResource) ImportState(ctx context.Context, req resource.ImportStateRequest, resp *resource.ImportStateResponse) {
	resource.ImportStatePassthroughID(ctx, path.Root("id"), req, resp)
}
