"use client"

import { useEffect, useState } from "react"
import { CalendarSync, Copy } from "lucide-react"
import { toast } from "sonner"
import { bookingsApi, calendarUrl } from "@/lib/api"
import type { CalendarLink } from "@/lib/types"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"

const action =
  "flex h-9 items-center gap-1.5 border border-border-default px-3 text-[10px] font-medium uppercase tracking-[0.2em] text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"

export function CalendarLinks() {
  const [links, setLinks] = useState<CalendarLink[]>([])
  const [resetting, setResetting] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    bookingsApi
      .calendars()
      .then(setLinks)
      .catch(() => {})
  }, [])

  if (!links.length) return null

  const copy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url)
      toast.success("Link copied")
    } catch {
      toast.error("Couldn't copy, your browser blocked it")
    }
  }

  const reset = async (key: string) => {
    setBusy(true)
    try {
      setLinks(await bookingsApi.resetCalendar(key))
      setResetting(null)
      toast.success("New link made, the old one stopped working")
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Couldn't reset the link")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog onOpenChange={() => setResetting(null)}>
      <DialogTrigger
        render={
          <button className="flex h-11 items-center gap-2 border border-border-default px-5 text-[11px] font-semibold uppercase tracking-[0.2em] text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary">
            <CalendarSync className="size-3.5" />
            Calendar
          </button>
        }
      />
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Shoots in your calendar</DialogTitle>
          <DialogDescription>
            Subscribe once and new, moved and canceled shoots update on their own. Google can take up to a day.
          </DialogDescription>
        </DialogHeader>
        <ul className="divide-y divide-border-subtle border-y border-border-subtle">
          {links.map((link) => {
            const url = calendarUrl(link.path)
            const webcal = url.replace(/^https?:/, "webcal:")
            return (
              <li key={link.key} className="space-y-3 py-4">
                <div className="flex items-center justify-between gap-3">
                  <p className="text-sm text-text-primary">{link.name}</p>
                  {resetting !== link.key && (
                    <button
                      className="py-1 text-[13px] text-text-muted transition-colors hover:text-text-primary"
                      onClick={() => setResetting(link.key)}
                    >
                      Reset link
                    </button>
                  )}
                </div>
                {resetting === link.key ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="mr-auto text-[13px] text-text-secondary">The current link will stop working.</span>
                    <button className={action} disabled={busy} onClick={() => setResetting(null)}>
                      Keep it
                    </button>
                    <button className={action} disabled={busy} onClick={() => reset(link.key)}>
                      Reset
                    </button>
                  </div>
                ) : (
                  <div className="flex flex-wrap items-center gap-2">
                    <a className={action} href={webcal}>
                      Apple
                    </a>
                    <a
                      className={action}
                      href={`https://calendar.google.com/calendar/r?cid=${encodeURIComponent(webcal)}`}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      Google
                    </a>
                    <button className={action} onClick={() => copy(url)}>
                      <Copy className="size-3" />
                      Copy link
                    </button>
                  </div>
                )}
              </li>
            )
          })}
        </ul>
        <p className="text-[13px] text-text-muted">
          Anyone with a link can see client names, phone numbers and locations. Reset it if it gets out.
        </p>
      </DialogContent>
    </Dialog>
  )
}
