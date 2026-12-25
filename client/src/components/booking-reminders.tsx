"use client"

import { useState } from "react"
import { toast } from "sonner"
import { bookingsApi } from "@/lib/api"
import { fmtDay, fmtStamp } from "@/lib/bookings"
import type { Booking } from "@/lib/types"
import { Switch } from "@/components/ui/switch"

export function BookingReminders({ booking: b, onDone }: { booking: Booking; onDone: (r: Booking["reminders"]) => void }) {
  const [busy, setBusy] = useState(false)
  const r = b.reminders
  if (!r) return null
  const first = b.client.full_name.split(" ")[0]

  const toggle = async (on: boolean) => {
    setBusy(true)
    try {
      onDone((await bookingsApi.reminders(b.number, on)).reminders)
      toast.success(on ? "Reminders are on" : `${first} won't get reminders`)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Couldn't change reminders")
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <label className="flex items-start justify-between gap-4">
        <span>
          <span className="block text-sm text-text-primary">Email {first} automatically</span>
          <span className="mt-1 block text-[13px] text-text-secondary">
            For signing, the shoot date, payments due and picking favorites.
          </span>
        </span>
        <Switch checked={r.on} disabled={busy} onCheckedChange={toggle} className="mt-1" />
      </label>
      {r.on && r.upcoming.length === 0 && r.sent.length === 0 && (
        <p className="text-[13px] text-text-muted">Nothing scheduled right now.</p>
      )}
      {(r.upcoming.length > 0 || r.sent.length > 0) && (
        <ul className="space-y-2 border-t border-border-subtle pt-4 text-[13px]">
          {r.upcoming.map((x, i) => (
            <li key={`u${i}`} className="flex items-baseline justify-between gap-3">
              <span className="text-text-primary">{x.label}</span>
              <span className="shrink-0 text-text-muted">{fmtDay(x.on, "short")}</span>
            </li>
          ))}
          {r.sent.map((x, i) => (
            <li key={`s${i}`} className="flex items-baseline justify-between gap-3 text-text-muted">
              <span>{x.label}</span>
              <span className="shrink-0">Sent {fmtStamp(x.at)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
