import { NextResponse } from "next/server"
import { render } from "@react-email/render"
import { textOptions } from "@/emails/shell"
import LoginLinkEmail, { loginLinkSubject } from "@/emails/login-link"
import ClientInviteEmail, { clientInviteSubject } from "@/emails/client-invite"
import VerifyEmail, { verifyEmailSubject } from "@/emails/verify-email"
import NewDownloadEmail, { newDownloadSubject } from "@/emails/new-download"
import NewVideoEmail, { newVideoSubject } from "@/emails/new-video"
import AlbumRevisionEmail, { albumRevisionSubject } from "@/emails/album-revision"
import BookingInviteEmail, { bookingInviteSubject } from "@/emails/booking-invite"
import BookingReminderEmail, { bookingReminderSubject, type BookingReminderProps } from "@/emails/booking-reminder"
import BookingSignedEmail, { bookingSignedSubject } from "@/emails/booking-signed"
import BookingRevisedEmail, { bookingRevisedSubject } from "@/emails/booking-revised"
import PaymentReceivedEmail, { paymentReceivedSubject } from "@/emails/payment-received"
import GalleryDeliveredEmail, { galleryDeliveredSubject } from "@/emails/gallery-delivered"
import GalleryUnlockedEmail, { galleryUnlockedSubject } from "@/emails/gallery-unlocked"

// templates registered for the backend to render. add new ones here.
const templates = {
  "login-link": {
    component: LoginLinkEmail,
    subject: () => loginLinkSubject(),
  },
  "client-invite": {
    component: ClientInviteEmail,
    subject: (p: { albumName: string }) => clientInviteSubject(p.albumName),
  },
  "verify-email": {
    component: VerifyEmail,
    subject: () => verifyEmailSubject(),
  },
  "new-download": {
    component: NewDownloadEmail,
    subject: (p: { albumName: string }) => newDownloadSubject(p.albumName),
  },
  "new-video": {
    component: NewVideoEmail,
    subject: (p: { albumName: string }) => newVideoSubject(p.albumName),
  },
  "album-revision": {
    component: AlbumRevisionEmail,
    subject: (p: { albumName: string; revisionNumber: number }) =>
      albumRevisionSubject(p.albumName, p.revisionNumber),
  },
  "booking-invite": {
    component: BookingInviteEmail,
    subject: () => bookingInviteSubject(),
  },
  "booking-revised": {
    component: BookingRevisedEmail,
    subject: (p: { bookingNumber: string }) => bookingRevisedSubject(p.bookingNumber),
  },
  "booking-reminder": {
    component: BookingReminderEmail,
    subject: (p: BookingReminderProps) => bookingReminderSubject(p),
  },
  "booking-signed": {
    component: BookingSignedEmail,
    subject: (p: { bookingNumber: string }) => bookingSignedSubject(p.bookingNumber),
  },
  "payment-received": {
    component: PaymentReceivedEmail,
    subject: (p: { amount: string; bookingNumber: string }) =>
      paymentReceivedSubject(p.amount, p.bookingNumber),
  },
  "gallery-delivered": {
    component: GalleryDeliveredEmail,
    subject: (p: { albumName: string }) => galleryDeliveredSubject(p.albumName),
  },
  "gallery-unlocked": {
    component: GalleryUnlockedEmail,
    subject: (p: { albumName: string }) => galleryUnlockedSubject(p.albumName),
  },
} as const

type TemplateName = keyof typeof templates

export async function POST(req: Request) {
  // shared secret — keeps the endpoint from being used as a render-spam target
  const expected = process.env.EMAIL_RENDER_SECRET
  const got = req.headers.get("x-email-secret")
  if (!expected || got !== expected) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 })
  }

  let body: { template?: string; props?: Record<string, unknown> }
  try {
    body = await req.json()
  } catch {
    return NextResponse.json({ error: "invalid json" }, { status: 400 })
  }

  const name = body.template as TemplateName | undefined
  if (!name || !(name in templates)) {
    return NextResponse.json({ error: `unknown template "${name}"` }, { status: 400 })
  }

  const t = templates[name]
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const Component = t.component as any
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const props = (body.props as any) || {}

  const email = <Component {...props} />
  const html = await render(email)
  // spam filters score html-only mail worse, so Resend gets a text part too
  const text = await render(email, { plainText: true, htmlToTextOptions: textOptions })
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const subject = (t.subject as any)(props)
  return NextResponse.json({ subject, html, text })
}
