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
} from '../modules/contracts/pages'
import { VendorDetailPage, VendorsPage } from '../modules/vendors/pages'
import { MembersPage } from '../modules/identity/MembersPage'
import { DashboardPage, ModulePlaceholder, NotFoundPage } from '../modules/pages'
import { AuthProvider } from '../services/auth'
import { ErrorBoundary } from '../shared/ErrorBoundary'

export const routes: RouteObject[] = [
  { path: '/login', element: <LoginPage /> },
  { path: '/register', element: <RegisterPage /> },
  { path: '/accept-invitation', element: <AcceptInvitationPage /> },
  { path: '/forgot-password', element: <ForgotPasswordPage /> },
  { path: '/reset-password', element: <ResetPasswordPage /> },
  {
    path: '/',
    element: <Shell />,
    children: [
      { index: true, element: <DashboardPage /> },
      { path: 'team', element: <MembersPage /> },
      { path: 'vendors', element: <VendorsPage /> },
      { path: 'vendors/:id', element: <VendorDetailPage /> },
      { path: 'contracts', element: <ContractsPage /> },
      { path: 'contracts/templates', element: <ContractTemplatesPage /> },
      { path: 'contracts/:id', element: <ContractDetailPage /> },
      ...NAV_ITEMS.filter(
        (n) => !['/', '/team', '/vendors', '/contracts'].includes(n.to),
      ).map(
        (n) => ({
          path: n.to.slice(1),
          element: <ModulePlaceholder title={n.label} />,
        }),
      ),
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
