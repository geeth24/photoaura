"use client"

import { CalendarPlus } from "lucide-react"
import { calendarUrl } from "@/lib/api"
import type { Booking } from "@/lib/types"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

export function AddToCalendar({ links }: { links: NonNullable<Booking["calendar"]> }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={
          <button className="flex h-11 w-full items-center justify-center gap-2 border border-border-default px-5 text-[11px] font-semibold uppercase tracking-[0.2em] text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary">
            <CalendarPlus className="size-3.5" />
            Add to calendar
          </button>
        }
      />
      <DropdownMenuContent>
        <DropdownMenuItem className="py-2.5" render={<a href={calendarUrl(links.file)} />}>
          Apple or Outlook
        </DropdownMenuItem>
        <DropdownMenuItem
          className="py-2.5"
          render={<a href={links.google} target="_blank" rel="noopener noreferrer" />}
        >
          Google Calendar
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
