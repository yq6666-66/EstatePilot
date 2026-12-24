import { useState, type FormEvent } from 'react'
import { Alert, Button, Input } from 'antd'
import { ArrowRight, CircleHelp, LockKeyhole, UserRound } from 'lucide-react'
import { api } from '../shared/api'
import { Brand } from '../shared/ui'
import { restart } from './common'
import './portal.css'

export default function EnterpriseLogin({ help }: { help: () => void }) {
  const [newUser, signup] = useState(false),
    [error, warn] = useState(''),
    [busy, start] = useState('')
  async function submit(e?: FormEvent<HTMLFormElement>) {
    e?.preventDefault()
    const data = e ? Object.fromEntries(new FormData(e.currentTarget)) : {}
    const kind = !e ? 'guest' : newUser ? 'register' : 'login'
    if (busy) return
    start(kind)
    warn('')
    try {
      await api('/portal/' + kind, 'POST', data)
      restart()
    } catch (ex) {
      warn((ex as Error).message)
      start('')
    }
  }
  return (
    <main className="login ep-enter">
      <aside>
        <Brand />
        <div className="loginRule" />
        <h1>AI 房产经纪业务助手</h1>
        <p>RESIDENTIAL LEASING</p>
      </aside>
      <div className="loginForm">
        <div>
          <div className="between loginTop">
            <b>企业工作空间　 /　 模拟试点</b>
            <button onClick={help}>
              <CircleHelp size={17} /> 使用帮助
            </button>
          </div>
          <h1>{newUser ? '创建试用账号' : '登录工作台'}</h1>
          <p className="sub">
            {newUser
              ? '有名额时自动开通个人空间，连续闲置 7 天后清理。名额已满也可以加入企业。'
              : '查看客户需求，安排带看，与同事交接进度。'}
          </p>
          <form onSubmit={submit} key={String(newUser)}>
            <label htmlFor="ep-username">用户名</label>
            <Input
              id="ep-username"
              name="username"
              required
              minLength={3}
              maxLength={32}
              pattern="[a-zA-Z0-9_]{3,32}"
              placeholder={newUser ? '3 至 32 位字母、数字或下划线' : '输入用户名'}
              prefix={<UserRound size={17} />}
              autoComplete="username"
            />
            {newUser && (
              <>
                <label htmlFor="ep-alias">显示名称</label>
                <Input
                  id="ep-alias"
                  name="name"
                  maxLength={30}
                  required
                  placeholder="请使用虚构称呼"
                  autoComplete="off"
                />
              </>
            )}
            <label htmlFor="ep-password">密码</label>
            <Input.Password
              id="ep-password"
              name="password"
              required
              minLength={newUser ? 10 : undefined}
              maxLength={100}
              placeholder={newUser ? '至少 10 位' : '输入密码'}
              prefix={<LockKeyhole size={17} />}
              autoComplete={newUser ? 'new-password' : 'current-password'}
            />
            {error && <Alert type="error" showIcon message={error} />}
            <Button
              type="primary"
              htmlType="submit"
              disabled={!!busy}
              loading={!!busy && busy !== 'guest'}
              block
            >
              {newUser ? '注册并继续' : '登录'}
              <ArrowRight size={18} />
            </Button>
          </form>
          <div className="between ep-enter-switch">
            <button
              className="text-link"
              disabled={!!busy}
              onClick={() => {
                warn('')
                signup(!newUser)
              }}
            >
              {newUser ? '已有账号，登录' : '注册试用账号'}
            </button>
            <Button loading={busy === 'guest'} disabled={!!busy} onClick={() => submit()}>
              游客体验
            </Button>
          </div>
          <p className="sub ep-disclaimer">
            仅使用虚构资料。可手工录入或查看样例回放，预约和消息只保存在模拟环境中。
          </p>
        </div>
      </div>
    </main>
  )
}
