@extends('layout')

@section('title', 'Staff login')

@section('content')
    <h1>Staff login</h1>
    <form method="POST" action="{{ route('login') }}">
        @csrf
        <label>Email
            <input type="email" name="email" value="{{ old('email') }}" required autofocus>
        </label>
        <label>Password
            <input type="password" name="password" required>
        </label>
        @error('email')
            <div class="error">{{ $message }}</div>
        @enderror
        <button type="submit">Sign in</button>
    </form>
@endsection
