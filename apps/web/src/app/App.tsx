import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createBrowserRouter, RouterProvider, type RouteObject } from 'react-router-dom'
import { NAV_ITEMS, Shell } from '../components/Shell'
import {
  AcceptInvitationPage,
  ForgotPasswordPage,
  LoginPage,
  RegisterPage,
  ResetPasswordPage,
} from '../modules/identity/pages'
import {
  ContractDetailPage,
  ContractsPage,
  ContractTemplatesPage,
  ExternalSharePage,
} from '../modules/contracts/pages'
import { SignPortalPage } from '../modules/contracts/SignPortalPage'
import { FormAnalyticsPage } from '../modules/forms/FormAnalyticsPage'
import { FormBuilderPage } from '../modules/forms/FormBuilderPage'
import { FormPortalIntegrationsPage } from '../modules/forms/FormPortalIntegrationsPage'
import { FormsPage } from '../modules/forms/FormsPage'
import { FormSubmitPage } from '../modules/forms/FormSubmitPage'
import { PublicFormPage } from '../modules/forms/PublicFormPage'
import { SubmissionDetailPage } from '../modules/forms/SubmissionDetailPage'
import { SubmissionsPage } from '../modules/forms/SubmissionsPage'
import { SecuritySettingsPage } from '../modules/vault/SecuritySettingsPage'
import { SecurityDashboardPage } from '../modules/vault/SecurityDashboardPage'
import { VaultHealthPage } from '../modules/vault/VaultHealthPage'
import { VaultItemDetailPage } from '../modules/vault/VaultItemDetailPage'
import { VaultPage } from '../modules/vault/VaultPage'
import { AiOverviewPage } from '../modules/trust_ai/AiOverviewPage'
import { AiPlansPage } from '../modules/trust_ai/AiPlansPage'
import { AiResultDetailPage } from '../modules/trust_ai/AiResultDetailPage'
import { AiReviewQueuePage } from '../modules/trust_ai/AiReviewQueuePage'
import { AiSettingsPage } from '../modules/trust_ai/AiSettingsPage'
import { ComplianceOverviewPage } from '../modules/privacy_compliance/ComplianceOverviewPage'
import { ControlDetailPage } from '../modules/privacy_compliance/ControlDetailPage'
import { PrivacyDepthPage } from '../modules/privacy_compliance/PrivacyDepthPage'
import { FrameworksPage } from '../modules/privacy_compliance/FrameworksPage'
import { ControlsPage } from '../modules/privacy_compliance/ControlsPage'
import { DsarDetailPage } from '../modules/privacy_compliance/DsarDetailPage'
import { InventoryPage } from '../modules/privacy_compliance/InventoryPage'
import { LegalHoldsPage } from '../modules/privacy_compliance/LegalHoldsPage'
import { RetentionPage } from '../modules/privacy_compliance/RetentionPage'
import { VendorDetailPage, VendorsPage } from '../modules/vendors/pages'
import { DocumentLibraryPage } from '../modules/documents/DocumentLibraryPage'
import { AuditPage } from '../modules/audit/AuditPage'
import { NotificationInbox } from '../modules/notifications/NotificationInbox'
import { NotificationPreferences } from '../modules/notifications/NotificationPreferences'
import { SettingsPage } from '../modules/settings/SettingsPage'
import { WorkflowPage } from '../modules/workflow/WorkflowPage'
import { CalendarPage } from '../modules/calendar/CalendarPage'
import { BillingPage } from '../modules/billing/BillingPage'
import { UebaPage } from '../modules/vault/UebaPage'
import { AiTrainingPage } from '../modules/trust_ai/AiTrainingPage'
import { MembersPage } from '../modules/identity/MembersPage'
import { EnterpriseIdentityPage } from '../modules/identity/EnterpriseIdentityPage'
import { DashboardPage, ModulePlaceholder, NotFoundPage } from '../modules/pages'
import { AuthProvider } from '../services/auth'
import { ErrorBoundary } from '../shared/ErrorBoundary'

export const routes: RouteObject[] = [
  { path: '/login', element: <LoginPage /> },
  { path: '/register', element: <RegisterPage /> },
  { path: '/accept-invitation', element: <AcceptInvitationPage /> },
  { path: '/forgot-password', element: <ForgotPasswordPage /> },
  { path: '/reset-password', element: <ResetPasswordPage /> },
  { path: '/shared-contract/:token', element: <ExternalSharePage /> },
  { path: '/sign/:token', element: <SignPortalPage /> },
  { path: '/f/:token', element: <PublicFormPage /> },
  {
    path: '/',
    element: <Shell />,
    children: [
      { index: true, element: <DashboardPage /> },
      { path: 'team', element: <MembersPage /> },
      { path: 'vendors', element: <VendorsPage /> },
      { path: 'documents', element: <DocumentLibraryPage /> },
      { path: 'vendors/:id', element: <VendorDetailPage /> },
      { path: 'contracts', element: <ContractsPage /> },
      { path: 'contracts/templates', element: <ContractTemplatesPage /> },
      { path: 'contracts/:id', element: <ContractDetailPage /> },
      { path: 'forms', element: <FormsPage /> },
      { path: 'forms/analytics', element: <FormAnalyticsPage /> },
      { path: 'forms/portal', element: <FormPortalIntegrationsPage /> },
      { path: 'forms/:id', element: <FormBuilderPage /> },
      { path: 'forms/:id/submit', element: <FormSubmitPage /> },
      { path: 'form-submissions', element: <SubmissionsPage /> },
      { path: 'form-submissions/:id', element: <SubmissionDetailPage /> },
      { path: 'vault', element: <VaultPage /> },
      { path: 'vault/health', element: <VaultHealthPage /> },
      { path: 'vault/:id', element: <VaultItemDetailPage /> },
      { path: 'security', element: <SecuritySettingsPage /> },
      { path: 'security-dashboard', element: <SecurityDashboardPage /> },
      { path: 'enterprise-identity', element: <EnterpriseIdentityPage /> },
      { path: 'ai-review', element: <AiOverviewPage /> },
      { path: 'ai-review/plans', element: <AiPlansPage /> },
      { path: 'ai-review/queue', element: <AiReviewQueuePage /> },
      { path: 'ai-review/results/:resultId', element: <AiResultDetailPage /> },
      { path: 'ai-review/settings', element: <AiSettingsPage /> },
      { path: 'ai-review/training', element: <AiTrainingPage /> },
      { path: 'compliance', element: <ComplianceOverviewPage /> },
      { path: 'compliance/requests/:id', element: <DsarDetailPage /> },
      { path: 'compliance/controls', element: <ControlsPage /> },
      { path: 'compliance/frameworks', element: <FrameworksPage /> },
      { path: 'compliance/incidents', element: <PrivacyDepthPage /> },
      { path: 'compliance/controls/:id', element: <ControlDetailPage /> },
      { path: 'compliance/holds', element: <LegalHoldsPage /> },
      { path: 'compliance/retention', element: <RetentionPage /> },
      { path: 'compliance/inventory', element: <InventoryPage /> },
      { path: 'audit', element: <AuditPage /> },
      { path: 'notifications', element: <NotificationInbox /> },
      { path: 'notifications/preferences', element: <NotificationPreferences /> },
      { path: 'workflow', element: <WorkflowPage /> },
      { path: 'calendar', element: <CalendarPage /> },
      { path: 'billing', element: <BillingPage /> },
      { path: 'ueba', element: <UebaPage /> },
      { path: 'settings', element: <SettingsPage /> },
      ...NAV_ITEMS.filter(
        (n) =>
          ![
            '/',
            '/team',
            '/vendors',
            '/contracts',
            '/forms',
            '/vault',
            '/ai-review',
            '/compliance',
            '/audit',
            '/notifications',
            '/notifications/preferences',
            '/settings',
          ].includes(n.to),
      ).map((n) => ({
        path: n.to.slice(1),
        element: <ModulePlaceholder title={n.label} />,
      })),
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
})

export function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <RouterProvider router={createBrowserRouter(routes)} />
        </AuthProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  )
}
