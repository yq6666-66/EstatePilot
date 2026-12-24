import ReactDOM from 'react-dom/client'
import { ConfigProvider, App as AntApp } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from './App'
import './style.css'
const client = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: true, staleTime: 10000 } },
})
ReactDOM.createRoot(document.getElementById('root')!).render(
  <ConfigProvider
    locale={zhCN}
    theme={{
      token: {
        colorPrimary: '#103e35',
        colorLink: '#11584a',
        colorText: '#162e2a',
        colorTextSecondary: '#51645f',
        colorError: '#923c29',
        colorBgContainer: '#fffefa',
        colorBgElevated: '#fffefa',
        colorBorder: '#84978e',
        colorSplit: '#dadfd8',
        borderRadius: 6,
        controlHeight: 42,
        fontSize: 15,
        fontFamily: '"Noto Sans SC","Microsoft YaHei",sans-serif',
      },
      components: {
        Button: { primaryShadow: 'none', defaultShadow: 'none', fontWeight: 600 },
        Modal: { titleFontSize: 20 },
        Drawer: { paddingLG: 24 },
      },
    }}
  >
    <QueryClientProvider client={client}>
      <AntApp>
        <App />
      </AntApp>
    </QueryClientProvider>
  </ConfigProvider>,
)
