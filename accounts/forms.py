from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User


class EmailAuthenticationForm(AuthenticationForm):
    username = forms.EmailField(
        max_length=50,
        label='Correo electrónico',
        widget=forms.EmailInput(
            attrs={'autofocus': True, 'autocomplete': 'username', 'maxlength': '50'}
        ),
    )
    password = forms.CharField(
        max_length=20,
        label='Contraseña',
        strip=False,
        widget=forms.PasswordInput(
            attrs={'autocomplete': 'current-password', 'maxlength': '20'}
        ),
    )

    def clean_username(self):
        email = self.cleaned_data['username'].strip().lower()
        if '@' in email:
            user = User.objects.filter(email__iexact=email).only('username').first()
            if user is not None:
                return user.get_username()
        return email


class SignUpForm(UserCreationForm):
    username = forms.CharField(
        min_length=3,
        max_length=20,
        label='Nombre de usuario',
        help_text='Usa solo letras, sin espacios, números ni símbolos.',
        error_messages={
            'min_length': 'El nombre de usuario debe tener al menos 3 caracteres.',
            'max_length': 'El nombre de usuario no puede superar los 20 caracteres.',
        },
        widget=forms.TextInput(
            attrs={
                'placeholder': 'Tu nombre de usuario',
                'autocomplete': 'username',
                'minlength': '3',
                'maxlength': '20',
            }
        ),
    )
    email = forms.EmailField(
        max_length=254,
        label='Correo electrónico',
        widget=forms.EmailInput(attrs={'placeholder': 'tu@empresa.com', 'autocomplete': 'email'}),
    )

    class Meta:
        model = User
        fields = ('username', 'email')

    def clean_username(self):
        username = super().clean_username()
        if not username.isalpha():
            raise forms.ValidationError(
                'El nombre de usuario solo puede contener letras, sin espacios, números ni símbolos.'
            )
        return username

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Ya existe una cuenta registrada con este correo.')
        return email