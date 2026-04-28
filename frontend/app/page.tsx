export default function HomePage() {
  return (
    <main className="min-h-screen bg-slate-950 px-6 py-20 text-slate-50">
      <h1>Diabetes AI Scientist Workstation</h1>
      <p>Research-first AI scientist workstation for diabetes discovery.</p>
      <div className="mt-8 flex gap-4">
        <a href="/login">Login</a>
        <a href="/register">Register</a>
      </div>
    </main>
  );
}
