import jwt
import datetime
from flask import Blueprint, request, jsonify, render_template
from functools import wraps
from models import db, User, Account, Transaction
from werkzeug.security import generate_password_hash, check_password_hash

main = Blueprint('main', __name__)
SECRET_KEY = "WAVE_SECURE_KEY_2026"

# ==========================================
# 1. DECORATEUR DE SECURITE (JWT TOKEN)
# ==========================================
def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = request.headers.get('x-access-token')
        if not token: 
            return jsonify({'message': 'Token manquant'}), 401
        try:
            data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
            current_user = User.query.get(data['user_id'])
        except: 
            return jsonify({'message': 'Session expirée'}), 401
        return f(current_user, *args, **kwargs)
    return decorated

# ==========================================
# 2. ROUTES DE NAVIGATION
# ==========================================
@main.route('/')
def login_page():
    return render_template('auth.html')

@main.route('/dashboard')
def dashboard_page(): 
    return render_template('dashboard.html')

# ==========================================
# 3. API DE CONNEXION (LOGIN CORRIGÉ)
# ==========================================
@main.route('/api/login', methods=['POST'])
def login():
    data = request.json
    user = User.query.filter_by(email=data['email']).first()
    
    if user and (user.password_hash == data['password'] or check_password_hash(user.password_hash, data['password'])):
        token = jwt.encode({'user_id': user.id, 'exp': datetime.datetime.utcnow() + datetime.timedelta(hours=24)}, SECRET_KEY)
        
        # On va chercher son compte en base de données
        acc = Account.query.filter_by(user_id=user.id).first()
        
        # Sécurité démo : si le compte n'existe pas encore dans MySQL, on le crée proprement
        if not acc:
            num_auto = f"NX-{user.id:06d}"
            acc = Account(numero_compte=num_auto, solde=500000.0, user_id=user.id)
            db.session.add(acc)
            db.session.commit()
            
        # IMPORTANT : On envoie 'num_compte' pour s'aligner DIRECTEMENT sur ton auth.html !
        return jsonify({
            'token': token, 
            'nom': user.nom, 
            'solde': acc.solde, 
            'num': acc.numero_compte,
            'num_compte': acc.numero_compte  # Résout le bug du localStorage
        })
        
    return jsonify({'message': 'Erreur de connexion. Vérifiez vos identifiants.'}), 401

# ==========================================
# 4. API DE TRANSFERT (STRICTEMENT TYPE WAVE VIA EMAIL)
# ==========================================
@main.route('/api/transfert', methods=['POST'])
@token_required
def transfert(current_user):
    data = request.json
    try:
        # Modèle Wave pur : On récupère la saisie de l'émetteur (l'email du destinataire)
        email_destinataire = str(data.get('dest_num', '')).strip()
        amt = float(data['amount'])

        # 1. On récupère le compte de l'émetteur connecté
        exp = Account.query.filter_by(user_id=current_user.id).first()
        if not exp:
            return jsonify({"message": "Compte émetteur introuvable ou inactif"}), 400
            
        # 2. Contrôle strict du solde
        if exp.solde < amt: 
            return jsonify({"message": f"Solde insuffisant ! Votre solde actuel est de {exp.solde} FCFA"}), 400

        # 3. Sécurité : Pas d'envoi à soi-même
        if current_user.email == email_destinataire:
            return jsonify({"message": "Opération invalide : Vous ne pouvez pas vous envoyer d'argent à vous-même"}), 400

        # 4. Recherche stricte de l'utilisateur destinataire par son adresse email
        dest_user = User.query.filter_by(email=email_destinataire).first()
        if not dest_user:
            return jsonify({"message": f"Aucun utilisateur trouvé avec l'identifiant '{email_destinataire}'"}), 404

        # 5. Récupération du compte de ce destinataire
        dest = Account.query.filter_by(user_id=dest_user.id).first()
        if not dest:
            return jsonify({"message": "Le compte bancaire du destinataire n'est pas actif"}), 404

        # 6. Mouvements financiers réels
        exp.solde -= amt
        dest.solde += amt

        # 7. Création de l'historique de transaction basé sur tes clés étrangères (sender_id & receiver_id liés à account.id)
        nouvelle_transaction = Transaction(sender_id=exp.id, receiver_id=dest.id, montant=amt)
        db.session.add(nouvelle_transaction)
        db.session.commit()
        
        return jsonify({
            "message": "Succès", 
            "new_solde": exp.solde
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({"message": f"Erreur critique lors de la transaction : {str(e)}"}), 500

# ==========================================
# 5. API D'HISTORIQUE (LIÉE À TES CLÉS ENTIÈRES)
# ==========================================
@main.route('/api/transactions', methods=['GET'])
@token_required
def get_transactions(current_user):
    compte = Account.query.filter_by(user_id=current_user.id).first()
    if not compte:
        return jsonify([])
        
    # On récupère l'historique via les IDs de compte conformément à ton models.py
    historique = Transaction.query.filter(
        (Transaction.sender_id == compte.id) | (Transaction.receiver_id == compte.id)
    ).order_by(Transaction.timestamp.desc()).all()
    
    resultat = []
    for t in historique:
        type_trans = "Envoi" if t.sender_id == compte.id else "Réception"
        resultat.append({
            "type": type_trans,
            "montant": t.montant,
            "date": t.timestamp.strftime("%d/%m/%Y %H:%M")
        })
    return jsonify(resultat)
    # ==========================================
# ROUTE POUR AFFICHER LA PAGE D'INSCRIPTION
# ==========================================
@main.route('/register')
def register_page():
    return render_template('register.html')

# ==========================================
# API D'INSCRIPTION (CRÉATION DE L'UTILISATEUR + COMPTE)
# ==========================================
@main.route('/api/register', methods=['POST'])
def register():
    data = request.json
    nom = data.get('nom', '').strip()
    email = data.get('email', '').strip()
    password = data.get('password', '')

    if not nom or not email or not password:
        return jsonify({'message': 'Veuillez remplir tous les champs.'}), 400

    # Vérifier si l'utilisateur existe déjà
    user_existe = User.query.filter_by(email=email).first()
    if user_existe:
        return jsonify({'message': 'Cette adresse email est déjà utilisée.'}), 400

    try:
        # 1. Création de l'utilisateur dans la table User
        nouveau_user = User(nom=nom, email=email, password_hash=password)
        db.session.add(nouveau_user)
        db.session.commit()  # On commit ici pour générer son ID automatiquement

        # 2. Création automatique de son compte bancaire (Account)
        # On lui offre un solde de départ de 500 000 FCFA pour les tests de démo !
        num_auto = f"NX-{nouveau_user.id:06d}"
        nouveau_compte = Account(numero_compte=num_auto, solde=500000.0, user_id=nouveau_user.id)
        db.session.add(nouveau_compte)
        db.session.commit()

        return jsonify({'message': 'Compte créé avec succès ! Connectez-vous.'}), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({'message': f'Erreur lors de l\'inscription : {str(e)}'}), 500