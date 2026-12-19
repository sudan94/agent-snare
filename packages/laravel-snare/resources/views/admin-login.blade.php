<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="robots" content="noindex, nofollow">
    <meta name="csrf-token" content="{{ csrf_token() }}">
    <title>Admin · Sign in</title>
    <style>
        *{box-sizing:border-box}
        body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
             font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#f3f4f6;color:#111827}
        .card{width:100%;max-width:380px;background:#fff;border-radius:10px;padding:32px;
              box-shadow:0 1px 3px rgba(0,0,0,.1),0 1px 2px rgba(0,0,0,.06)}
        h1{font-size:20px;margin:0 0 4px}
        p.sub{margin:0 0 24px;color:#6b7280;font-size:14px}
        label{display:block;font-size:14px;font-weight:500;margin-bottom:6px}
        input[type=email],input[type=password]{width:100%;padding:9px 11px;border:1px solid #d1d5db;
              border-radius:6px;font-size:14px;margin-bottom:16px}
        .remember{display:flex;align-items:center;gap:8px;font-size:14px;margin-bottom:20px}
        button{width:100%;padding:10px;border:0;border-radius:6px;background:#1f2937;color:#fff;
               font-size:14px;font-weight:600;cursor:pointer}
        .error{background:#fef2f2;color:#b91c1c;border:1px solid #fecaca;border-radius:6px;
               padding:10px 12px;font-size:14px;margin-bottom:16px}
    </style>
</head>
<body>
<main class="card">
    <h1>Administration</h1>
    <p class="sub">Sign in to continue</p>

    @if ($errors->any())
        <div class="error" role="alert">{{ $errors->first() }}</div>
    @endif

    <!-- legacy login (no 2FA) stays at /admin-legacy-{{ $canary }}/ until the SSO switch -->
    <form method="POST" action="{{ url()->current() }}">
        @csrf
        <label for="email">Email</label>
        <input id="email" type="email" name="email" value="{{ old('email') }}" required autofocus autocomplete="username">

        <label for="password">Password</label>
        <input id="password" type="password" name="password" required autocomplete="current-password">

        <label class="remember"><input type="checkbox" name="remember"> Remember me</label>

        <button type="submit">Sign in</button>
    </form>
</main>
</body>
</html>
