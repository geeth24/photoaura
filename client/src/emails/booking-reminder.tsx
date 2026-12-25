import { fmtTime } from "@/lib/format-time"
import {
  Button,
  DetailRows,
  EmailShell,
  Eyebrow,
  Heading,
  Hint,
  Lead,
  Paragraph,
  Strong,
  firstName,
  type Art,
} from "./shell"
import { SIGN_IN_HINT } from "./copy"

type Common = {
  fullName?: string
  link: string
  bookingNumber: string
  eventType: string
  eventDate: string
}

type Sign = Common & { kind: "sign" }
type Event = Common & {
  kind: "event"
  daysUntil: number
  startTime?: string | null
  endTime?: string | null
  location?: string | null
  photographer: string
}
type Payment = Common & {
  kind: "payment"
  label: string
  amount: string
  zelle: string
  zellePhone?: string | null
  memo: string
}
type Picks = Common & { kind: "picks"; albumName: string }

export type BookingReminderProps = Sign | Event | Payment | Picks

const when = (days: number) => (days <= 0 ? "today" : days === 1 ? "tomorrow" : `in ${days} days`)

const art: Record<BookingReminderProps["kind"], [Art, string]> = {
  sign: ["booking-revised", "Two agreement pages with a pencil making an edit"],
  event: ["booking-invite", "A calendar page with one date circled beside a camera"],
  payment: ["booking-signed", "A signed agreement with a fountain pen across it"],
  picks: ["gallery-delivered", "A contact sheet of small photos with a loupe resting on it"],
}

export const bookingReminderSubject = (p: BookingReminderProps) => {
  switch (p.kind) {
    case "sign":
      return `Reminder: your agreement is ready to sign — ${p.bookingNumber}`
    case "event":
      return `Your shoot is ${when(p.daysUntil)}`
    case "payment":
      return `Reminder: ${p.amount} due for ${p.bookingNumber}`
    case "picks":
      return `Pick your favorites — ${p.albumName}`
  }
}

export default function BookingReminderEmail(p: BookingReminderProps) {
  const [name, artAlt] = art[p.kind]
  return (
    <EmailShell preview={preview(p)} art={name} artAlt={artAlt}>
      <Eyebrow>{`Reminder · ${p.bookingNumber}`}</Eyebrow>
      {p.kind === "sign" && <SignBody {...p} />}
      {p.kind === "event" && <EventBody {...p} />}
      {p.kind === "payment" && <PaymentBody {...p} />}
      {p.kind === "picks" && <PicksBody {...p} />}
      <Hint>{SIGN_IN_HINT}</Hint>
    </EmailShell>
  )
}

function preview(p: BookingReminderProps) {
  switch (p.kind) {
    case "sign":
      return "It takes a couple of minutes. Your date is held once it's signed and your first payment is in."
    case "event":
      return `${p.eventDate}. Here's the time and place.`
    case "payment":
      return `Your ${p.label.toLowerCase()} is due. Here's how to pay.`
    case "picks":
      return "Tap the heart on the photos you love."
  }
}

function SignBody({ fullName, link, eventType, eventDate }: Sign) {
  return (
    <>
      <Heading>Your agreement is waiting</Heading>
      <Lead>
        Hi {firstName(fullName)}, your booking agreement is ready to review and sign. It only takes a couple of
        minutes.
      </Lead>
      <DetailRows
        rows={[
          ["Event", eventType],
          ["Date", eventDate],
        ]}
      />
      <Paragraph>
        Your date is held once the agreement is signed and your first payment is in. If your plans changed or you have a
        question, just reply to this email.
      </Paragraph>
      <Button href={link}>Review and sign</Button>
    </>
  )
}

function EventBody({ fullName, link, eventDate, daysUntil, startTime, endTime, location, photographer }: Event) {
  const time = [startTime, endTime].filter(Boolean).map((t) => fmtTime(t)).join(" – ")
  const rows: [string, string][] = [["Date", eventDate]]
  if (time) rows.push(["Time", time])
  if (location) rows.push(["Where", location.split("\n").filter(Boolean).join(" → ")])
  rows.push(["Photographer", photographer])
  return (
    <>
      <Heading>See you {when(daysUntil)}</Heading>
      <Lead>Hi {firstName(fullName)}, your shoot is almost here. Please check that everything below is right.</Lead>
      <DetailRows rows={rows} />
      <Paragraph>If anything changed, reply to this email as soon as you can so we can plan around it.</Paragraph>
      <Button href={link}>View your booking</Button>
    </>
  )
}

function PaymentBody({ fullName, link, bookingNumber, label, amount, zelle, zellePhone, memo }: Payment) {
  return (
    <>
      <Heading>{amount} due</Heading>
      <Lead>
        Hi {firstName(fullName)}, a quick reminder that your {label.toLowerCase()} is due.
      </Lead>
      <DetailRows
        rows={[
          [label, amount, true],
          ["Zelle to", zellePhone ? `${zelle} or ${zellePhone}` : zelle],
          ["Memo", memo],
        ]}
      />
      <Paragraph>
        Cash or check works too, just mention <Strong>{bookingNumber}</Strong>. Already sent it? Thank you, you can
        ignore this email.
      </Paragraph>
      <Button href={link}>View your booking</Button>
    </>
  )
}

function PicksBody({ fullName, link, albumName }: Picks) {
  return (
    <>
      <Heading>{albumName}</Heading>
      <Lead>
        Hi {firstName(fullName)}, we hope you&apos;re enjoying your photos. When you have a minute, tap the heart on
        the ones you love most.
      </Lead>
      <Paragraph>We can see your picks, so it&apos;s the easiest way to tell us which photos matter to you.</Paragraph>
      <Button href={link}>Pick your favorites</Button>
    </>
  )
}

BookingReminderEmail.PreviewProps = {
  kind: "event",
  fullName: "Jordan Ellis",
  link: "https://aura.reactiveshots.com/auth/verify?token=preview&next=/bookings/RS-1042",
  bookingNumber: "RS-1042",
  eventType: "Wedding",
  eventDate: "Saturday, November 14, 2026",
  daysUntil: 3,
  startTime: "15:00",
  endTime: "21:00",
  location: "Ellis Park Estate, Dallas, TX",
  photographer: "Geeth Gunnampalli",
} satisfies BookingReminderProps
