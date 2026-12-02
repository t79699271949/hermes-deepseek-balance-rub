/**
 * deepseek-balance-rub — чип в статусбаре: баланс DeepSeek в рублях.
 * Данные приходят из своего backend-роута (/api/plugins/deepseek-balance-rub/balance),
 * ключ остаётся на хосте. Клик — обновить немедленно.
 */
import { cn, haptic, host, Tip, useQuery } from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'

const ID = 'deepseek-balance-rub'
const LOW_RUB = 500

const money = (n) =>
  n == null ? '—' : n.toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' ₽'

function Chip({ rest }) {
  const q = useQuery({
    queryKey: ['deepseek-balance-rub'],
    queryFn: () => rest('/balance'),
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
    retry: 1,
    staleTime: 30_000
  })

  const d = q.data
  const ok = d && d.ok !== false && d.balance
  const total = ok ? d.balance.total_rub : null
  const low = ok && total < LOW_RUB

  let text
  if (q.isLoading) text = '₽ …'
  else if (!ok) text = '₽ —'
  else text = (low ? '⚠ ' : '≈ ') + money(total)

  const tip = ok
    ? [
        `Баланс DeepSeek: ${money(total)}`,
        ...d.balance.wallets.map(
          (w) => `${w.currency}: ${w.total.toFixed(2)} → ${money(w.rub)}`
        ),
        `Курс ЦБ на ${d.cbr.date}: USD ${d.cbr.rates.USD.toFixed(4)} · CNY ${d.cbr.rates.CNY.toFixed(4)}`,
        d.spend_rub ? `Расход сегодня: ${money(d.spend_rub.today)}` : null,
        d.forecast
          ? `Прогноз: 3 дн. ${d.forecast["3"].avg_day_rub.toFixed(2)} ₽/день (~${Math.round(d.forecast["3"].days_left ?? 0)} дн.) · 7 дн. ${d.forecast["7"].avg_day_rub.toFixed(2)} ₽/день (~${Math.round(d.forecast["7"].days_left ?? 0)} дн.) · 14 дн. ${d.forecast["14"].avg_day_rub.toFixed(2)} ₽/день (~${Math.round(d.forecast["14"].days_left ?? 0)} дн.)`
          : null,
        low ? 'Мало — пополните, иначе вызовы упадут на Insufficient balance' : null,
        `обновлено ${d.generated_at}`
      ]
        .filter(Boolean)
        .join('\n')
    : d && d.error
      ? `Ошибка: ${d.error}`
      : 'Баланс недоступен'

  return jsx(Tip, {
    label: tip,
    children: jsx('button', {
      type: 'button',
      className: cn(
        'inline-flex h-full items-center gap-1 px-1.5 text-[0.6875rem] tabular-nums transition-colors',
        'hover:bg-(--chrome-action-hover) hover:text-foreground',
        low ? 'text-(--ui-accent)' : 'text-(--ui-text-tertiary)'
      ),
      onClick: () => {
        haptic('tap')
        q.refetch()
        host.notify({ kind: low ? 'warning' : 'info', message: tip.split('\n')[0] })
      },
      children: text
    })
  })
}

export default {
  id: ID,
  name: 'DeepSeek в рублях',
  register(ctx) {
    const rest = (path, opts) => ctx.rest(path, opts)
    ctx.register({
      id: 'chip',
      area: 'statusBar.right',
      order: 132,
      render: () => jsx(Chip, { rest })
    })
  }
}
