from robot.cuerpo.simulado import CuerpoSimulado


def test_avanza_en_espacio_libre():
    c = CuerpoSimulado()
    m = c.avanzar(50)
    assert m.completado and c.pose()["x_cm"] == 100.0


def test_frena_antes_de_la_mesa():
    c = CuerpoSimulado()
    m = c.avanzar(200)  # la mesa está a 142 cm del frente del robot
    assert not m.completado and "obstáculo" in m.motivo
    assert 120 < m.avance_cm < 130
    assert c.sensores()["ultrasonido_cm"] < 15


def test_gira_y_esquiva():
    c = CuerpoSimulado()
    c.girar(90)  # mira a la derecha
    assert c.pose()["rumbo_grados"] == 90
    m = c.avanzar(100)
    assert m.completado and c.pose()["y_cm"] == 250.0


def test_choca_al_retroceder_contra_la_pared():
    c = CuerpoSimulado()
    m = c.avanzar(-100)  # la pared de atrás está a 50 cm
    assert not m.completado and "choque" in m.motivo
    assert c.sensores()["tacto_presionado"] is True


def test_mapa_muestra_paredes_y_robot():
    c = CuerpoSimulado()
    c.avanzar(100)
    dibujo = c.mapa()
    assert "##" in dibujo and "S" in dibujo and "^" in dibujo
