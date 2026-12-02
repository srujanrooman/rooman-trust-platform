import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createBrowserRouter, RouterProvider, type RouteObject } from 'react-router-dom'
import { NAV_ITEMS, Shell } from '../components/Shell'
import { DashboardPage, LoginPage, ModulePlaceholder, NotFoundPage } from '../modules/pages'
import { ErrorBoundary } from '../shared/ErrorBoundary'

export const routes: RouteObject[] = [
  { path: '/login', element: <LoginPage /> },
  {
    path: '/',
    element: <Shell />,
    children: [
      { index: true, element: <DashboardPage /> },
      ...NAV_ITEMS.filter((n) => n.to !== '/').map((n) => ({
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
        <RouterProvider router={createBrowserRouter(routes)} />
      </QueryClientProvider>
    </ErrorBoundary>
  )
}
