import type { User } from "../api";
import AdminDashboard from "./AdminDashboard";
import UserDashboard from "./UserDashboard";

/** Admins get the platform dashboard (with the market view one tab away); members get the member dashboard. */
export default function Dashboard({ user }: { user: User }) {
  return user.is_admin ? <AdminDashboard user={user} /> : <UserDashboard user={user} />;
}