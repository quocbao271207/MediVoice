"""Build the Bidirectional Expanded Scenario Corpus (VI<->EN) grounded in Phase 3 VE & EV sample frameworks.

Generates:
1. ``data/phase3_expanded/bidirectional_scenarios_360.jsonl``:
   360 curated, high-precision parallel pairs across all 6 scenario frameworks observed in
   ``vi_to_en_samples_100.jsonl`` (VE) and ``en_to_vi_samples_100.jsonl`` (EV):
   - F1: Hotel, Travel, Airport & Public Transport (60 pairs)
   - F2: Telehealth GP Consultation, Medical Triage & First-Aid / Pharmacy (65 pairs)
   - F3: Banking, Call Center, Billing & Account Support (60 pairs)
   - F4: Smart Voice Assistant, IoT, Weather, Alarms & Media Commands (55 pairs)
   - F5: Shopping, Delivery, Electronics, Dining & Cafés (60 pairs)
   - F6: Office, Conferences, Product Design & Technical Meetings (60 pairs)
2. ``data/phase3_expanded/mt_bidirectional_expanded_train.jsonl``:
   Complete decontaminated bidirectional training manifest combining:
   - 80% Train split of VE (``vi_to_en_train_80.jsonl``, bidirectional)
   - 80% Train split of EV (``en_to_vi_train_80.jsonl``, bidirectional)
   - All 360 expanded scenario pairs in both directions (720 directional pairs)
   - Decontaminated clinical & general rehearsal pairs
   Strictly holds out 100% of ``vi_to_en_valid_20.jsonl``, ``en_to_vi_valid_20.jsonl``,
   ``general_validation_locked.jsonl``, ``general_blind_test_locked.jsonl``, and ``medical_safety_mt.jsonl``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _norm(text: str) -> str:
    return " ".join(text.strip().lower().split())


SCENARIO_FRAMEWORKS: dict[str, list[tuple[str, str]]] = {
    "F1_hotel_travel_transport": [
        ("Anh đang ở tầng mấy để tôi gọi nhân viên mang khăn lên?", "Which floor are you on so I can call staff to bring towels up?"),
        ("Tôi muốn thuê xe máy khoảng bốn tiếng chiều nay.", "I'd like to rent a motorbike for about four hours this afternoon."),
        ("Tôi định ra bến phà từ trưa, nhưng nhìn mưa lớn thế này thì sợ chuyến tàu bị lùi giờ.", "I planned to go to the ferry terminal at noon, but looking at this heavy rain, I'm afraid the boat will be delayed."),
        ("Có, vé vào cổng đã bao gồm trong giá thuê thuyền.", "Yes, the entrance ticket is included in the boat rental price."),
        ("Anh mang hành lý xuống quầy gửi đồ ở tầng một.", "Please take your luggage down to the storage counter on the first floor."),
        ("Đúng, tôi đang đứng ngay dưới biển báo lối ra số hai.", "Yes, I'm standing right under exit sign number two."),
        ("Mai tôi trả phòng khách sạn lúc bảy giờ rưỡi sáng.", "I'm checking out of the hotel at seven thirty tomorrow morning."),
        ("Anh đưa cô ấy ra thang máy ở cuối hành lang bên phải.", "Please take her to the lift at the end of the hallway on the right."),
        ("Sảnh đón khách nằm ở tầng trệt ngay cạnh quầy lễ tân đúng không?", "The reception lobby is on the ground floor right next to the front desk, right?"),
        ("Tôi có đặt bàn trước, nhưng đến muộn hơn dự kiến mười lăm phút.", "I have a table reservation, but I've arrived fifteen minutes later than expected."),
        ("Tôi nên đổi tàu ở ga nào để đi ra sân bay quốc tế?", "Which station should I transfer at to go to the international airport?"),
        ("Phòng họp đang được dọn dẹp, khoảng mười lăm phút nữa sẽ mở cửa.", "The meeting room is being cleaned, it'll be open in about fifteen minutes."),
        ("Xin lỗi, xe buýt này có chạy qua ga trung tâm thành phố không?", "Excuse me, does this bus go past the central city station?"),
        ("Xe bảy chỗ này có lắp sẵn ghế trẻ em ở hàng sau không?", "Does this seven-seater car have a child seat installed in the back row?"),
        ("Tôi cần liên hệ bộ phận đồ thất lạc ở nhà ga số hai.", "I need to contact the lost property office at terminal two."),
        ("Gia đình tôi đi cùng em bé, trên tàu có bàn thay tã không?", "My family is travelling with a baby. Is there a changing table on the train?"),
        ("Anh nghĩ mình làm rơi ví ở khu vực nào?", "Where do you think you dropped your wallet?"),
        ("Tôi đang đợi gần cổng phía bắc, ngay cạnh tiệm bánh mì.", "I'm waiting near the north gate, right next to the bakery."),
        ("Dịch vụ là ủi nhanh chỉ nhận quần áo trước bảy giờ tối.", "The express ironing service only accepts clothes before seven p.m."),
        ("Khi có chuông báo động, anh rời phòng ngay và đi cầu thang bộ.", "When the alarm rings, leave your room immediately and use the stairs."),
        ("Không hủy chuyến, hướng dẫn viên sẽ chuyển sang lịch trình tham quan bảo tàng.", "Not canceled, the tour guide will switch to the museum itinerary."),
        ("Chị có mang theo căn cước công dân hoặc hộ chiếu không?", "Do you have your ID card or passport with you?"),
        ("Thang máy khu B hiện có sử dụng được không?", "Can we use the lift in block B right now?"),
        ("Từ nhà ga đi bộ đến khu phố cổ mất khoảng bao nhiêu phút?", "How many minutes does it take to walk from the station to the old quarter?"),
        ("Tôi đã quẹt thẻ hai lần rồi nhưng cửa phòng vẫn chưa mở.", "I swiped the card twice already, but the room door still has not opened."),
        ("Hãy đặt cho tôi một chiếc taxi ra sân bay vào lúc sáu giờ sáng thứ Năm.", "Get me a taxi to take me to the airport on Thursday at 6:00 a.m."),
        ("Hãy gọi giúp tôi một xe đưa đón đến nhà ga lúc năm giờ rưỡi sáng mai.", "Please book me a shuttle to take me to the train station at 5:30 a.m. tomorrow."),
        ("Vé của bạn đã được xác nhận. Chuyến bay khởi hành lúc 14 giờ 20 và hạ cánh tại Tokyo lúc 9 giờ tối giờ địa phương.", "Now you have been booked. The flight leaves at 14:20 and your arrival in Tokyo will be at 9 p.m. local time."),
        ("Chuyến bay mang số hiệu VN 318 sẽ bắt đầu đón khách tại cửa số mười hai.", "Flight number VN 318 will begin boarding at gate twelve."),
        ("Quầy làm thủ tục hành lý quá khổ nằm ở phía bên trái sảnh chính.", "The oversized baggage check-in counter is on the left side of the main lobby."),
        ("Nếu chuyến bay đến trễ, xe đưa đón của khách sạn có chờ chúng tôi không?", "If the flight arrives late, will the hotel shuttle wait for us?"),
        ("Cho tôi hỏi chuyến tàu cuối cùng về trung tâm thành phố khởi hành lúc mấy giờ?", "Could you tell me what time the last train to the city center departs?"),
        ("Tôi để quên chiếc ba lô màu đen trên xe buýt số mười bốn sáng nay.", "I left my black backpack on bus number fourteen this morning."),
        ("Phòng đơn tầng ba có hướng nhìn ra biển không chị?", "Does the single room on the third floor have an ocean view?"),
        ("Bữa sáng tự chọn được phục vụ từ sáu giờ đến chín giờ rưỡi tại tầng hai.", "The buffet breakfast is served from six to nine thirty on the second floor."),
        ("Anh vui lòng giữ thẻ phòng và trả lại tại quầy lễ tân khi làm thủ tục trả phòng.", "Please keep your key card and return it to the front desk when checking out."),
        ("Chúng tôi có thể gửi nhờ hai vali ở quầy lễ tân đến năm giờ chiều không?", "Can we leave two suitcases at the reception desk until five p.m.?"),
        ("Cầu thang bộ thoát hiểm nằm ngay sau cánh cửa màu xanh cuối hành lang.", "The emergency exit stairs are right behind the blue door at the end of the corridor."),
        ("Mỗi lần đi tuyến xe buýt giờ cao điểm là tôi lại bị trễ giờ làm.", "Every single time I take the rush-hour bus, I end up being late for work."),
        ("Hôm nay tôi có phải lo tuyết dày làm tắc đường ra sân bay không?", "Am I going to have to worry about heavy snow blocking the road to the airport today?"),
        ("Bạn chỉ cần khoảng hai mươi đô la cho tiền vé tàu và bữa trưa.", "You'll just need roughly $20 for the train ticket and lunch money."),
        ("Bạn tôi lái xe riêng nên cả nhóm thường góp chung vài đô la tiền phí cầu đường.", "My friend is driving his car, so we usually all chip in a few dollars for toll fees."),
        ("Chúng tôi muốn đổi sang phòng hai giường đơn ở tầng thấp hơn.", "We'd like to change to a twin room on a lower floor."),
        ("Xin lỗi, ở khu vực phòng chờ này có ổ cắm sạc điện thoại không?", "Excuse me, are there phone charging outlets in this waiting lounge?"),
        ("Tàu cao tốc ra đảo đã ngừng chạy hôm nay do gió lớn.", "The express boat to the island has been suspended today due to strong winds."),
        ("Anh đi thẳng qua ngã tư rồi rẽ trái là thấy trạm tàu điện ngầm.", "Go straight past the intersection and turn left to find the subway station."),
        ("Vé khứ hồi đi trong ngày có được giảm giá mười phần trăm không?", "Does a same-day round-trip ticket get a ten percent discount?"),
        ("Tôi muốn đăng ký dịch vụ gọi báo thức lúc sáu giờ kém mười lăm sáng mai.", "I'd like to request a wake-up call at five forty-five tomorrow morning."),
        ("Bãi đỗ xe tầng hầm chỉ dành cho khách lưu trú có thẻ từ.", "The basement parking lot is only for registered guests with a key card."),
        ("Nếu trả phòng sau mười hai giờ trưa thì phí phụ thu tính thế nào?", "If I check out after twelve noon, how is the late fee calculated?"),
        ("Chuyến bay của bạn đã được đổi sang 18 giờ 15 tại nhà ga số một.", "Your flight has been rescheduled to 18:15 at terminal one."),
        ("Anh cho tôi xuống ở ngay trước cổng bệnh viện đa khoa nhé.", "Please drop me off right in front of the general hospital gate."),
        ("Khoảng mười phút nữa tài xế sẽ đến điểm đón trước cửa khách sạn.", "The driver will arrive at the pickup point in front of the hotel in about ten minutes."),
        ("Hành lý ký gửi của tôi vẫn chưa xuất hiện trên băng chuyền số ba.", "My checked baggage still has not appeared on carousel number three."),
        ("Chị vui lòng xuất trình thẻ lên tàu và hộ chiếu tại cổng kiểm soát.", "Please present your boarding pass and passport at the security gate."),
        ("Xe điện nội khu chạy miễn phí mỗi mười lăm phút một chuyến.", "The internal electric shuttle runs for free every fifteen minutes."),
        ("Tôi muốn đặt xe bảy chỗ đón tại sảnh chính lúc tám giờ tối.", "I would like to book a seven-seater car for pickup at the main lobby at eight p.m."),
        ("Ở nhà ga này có phòng chăm sóc em bé và bàn thay tã riêng không?", "Does this terminal have a baby care room and a separate changing table?"),
        ("Anh rẽ phải ở biển chỉ dẫn màu xanh là tới khu vực nhận lại đồ thất lạc.", "Turn right at the blue sign to reach the lost property collection area."),
        ("Được, hẹn gặp lại anh ở sảnh khách sạn sau bữa sáng nhé.", "Okay, see you again in the hotel lobby after breakfast."),
    ],
    "F2_telehealth_medical_firstaid": [
        ("Tôi có thể mua băng cố định cổ chân ở quầy thuốc này không?", "Can I buy an ankle fixation bandage at this pharmacy counter?"),
        ("Có, nhưng bác sĩ chuyên khoa sẽ quyết định phác đồ sau khi khám.", "Yes, but the specialist doctor will decide the regimen after the examination."),
        ("Từ sáng đến giờ chị đã uống thuốc hạ sốt nào chưa?", "Have you taken any fever-reducing medication since this morning?"),
        ("Tôi đã uống một viên giảm đau lúc bảy giờ sáng trước khi đến đây.", "I took a painkiller tablet at seven this morning before coming here."),
        ("Triệu chứng bắt đầu khoảng hai mươi phút trước, ngay sau khi tôi chạy bộ.", "The symptom started about twenty minutes ago, right after I went jogging."),
        ("Và tai trái của tôi hơi ù, trong người cảm thấy mệt mỏi khác thường.", "And my left ear is buzzing a bit. I'm just feeling unusually tired."),
        ("Điều tôi nghĩ chúng ta nên làm là đặt lịch khám trực tiếp tại phòng khám, vì đây không phải tình trạng cấp cứu.", "So what I think we could do is book you in for a face-to-face appointment at our clinic, as it's not an emergency."),
        ("Khi triệu chứng khó thở đó xuất hiện thì bệnh nhân bao nhiêu tuổi?", "How old was the patient when that shortness of breath happened?"),
        ("Có điều gì cụ thể mà bạn mong muốn được giải đáp trong buổi tư vấn y tế hôm nay không?", "Is there anything in particular that you hoped to get out of having this medical consultation today?"),
        ("Được rồi, tôi xin hỏi tiếp nhé. Bạn có tiền sử dị ứng với thuốc hay thức ăn nào không?", "Okay, I'm just moving on swiftly. Do you have any medication or food allergies at all?"),
        ("Về cơn đau ở vùng bụng đó, nó đau liên tục cả ngày hay lúc đau lúc hết?", "And with that stomach pain, is it there all the time or does it come and go?"),
        ("Vâng, khoảng hai ngày. Vậy tình trạng sốt cao của bạn kéo dài bao lâu?", "Yeah, about two days. And how long did you have the high fever for?"),
        ("Một số người mắc chứng mất ngủ cần dùng thuốc kê đơn để kiểm soát, nhưng chúng tôi chưa khuyến nghị dùng ngay bước đầu.", "Some people with insomnia do need to take prescription medication to control that, but that's not something we've suggested in the first instance."),
        ("Với tình trạng tiêu chảy cấp này, mỗi ngày bạn phải đi vệ sinh khoảng bao nhiêu lần?", "And with this acute diarrhea, how many times a day are you going to the toilet?"),
        ("Tôi không dùng thuốc điều trị dài ngày nào, nhưng tôi bị dị ứng nặng với đậu phộng và hải sản.", "Not on any long-term medication, but I'm severely allergic to peanuts and seafood."),
        ("Hiện tại bạn vẫn đang còn các triệu chứng chóng mặt này hay chúng đã giảm rồi?", "Now do you still have these dizziness symptoms right now or have they gone off now?"),
        ("Được rồi. Bạn có nhớ chính xác lúc cơn đau khởi phát thì mình đang làm việc gì không?", "Right, okay. Do you remember exactly what you were doing when the pain started?"),
        ("Gần đây bạn có đo nhịp tim của mình không, chẳng hạn bằng đồng hồ thông minh hoặc máy đo huyết áp?", "Have you measured your heart rate recently, either with a smartwatch or a blood pressure monitor?"),
        ("Điều khiến tôi thực sự lo lắng là triệu chứng tê tay này rất lạ và chưa từng xảy ra trước đây.", "But it's more about me being really concerned because this hand numbness is very weird and never happened before."),
        ("Tên tôi là Sarah Smith và ngày tháng năm sinh của tôi là ngày 20 tháng 4 năm 1980.", "My name is Sarah Smith and my date of birth is the 20th of April, 1980."),
        ("Cơn đau có nằm ở phía sau hốc mắt không? Đó có phải là điểm đau nhức nhất không?", "Is it behind the eye socket? Is that where the sharpest pain is?"),
        ("Được rồi, khoảng sáu giờ tối qua. Và mất bao lâu thì vết sưng ở cổ chân xuất hiện?", "Okay, around 6 o'clock last night. And how long did it take to develop the ankle swelling?"),
        ("Một số bệnh nhân có nguy cơ hình thành cục máu đông ở tĩnh mạch chân hoặc di chuyển lên phổi.", "Some patients can suffer with blood clots and those can either be found in the leg veins or in your lungs."),
        ("Ống hít màu xanh này bạn không dùng cố định mỗi ngày mà chỉ xịt khi lên cơn khó thở thôi đúng không?", "The blue inhaler, so you don't use it every day, you just use it on and off when short of breath, yeah?"),
        ("Tôi cảm thấy mình cần gọi ngay cho phòng khám để hỏi rõ xem triệu chứng này là bệnh gì.", "And I just felt like I needed to call the clinic to get some more information about what could be going on."),
        ("Tôi nghĩ bạn đang bị nhiễm trùng đường tiết niệu mức độ nhẹ có thể điều trị sớm, nên hôm nay tôi sẽ kê một đợt kháng sinh.", "I think we do have what we call a simple urinary tract infection which can be readily treated, so I'll give you a course of antibiotics today."),
        ("Khi đi tiểu bạn có cảm giác đau rát, có mùi bất thường hay phải đi tiểu nhiều lần hơn bình thường không?", "Do you have any burning pain or strong smell or having to go more often than normal?"),
        ("Bạn có nghĩ rằng có mối liên hệ giữa loại mỹ phẩm bạn mới dùng và triệu chứng phát ban trên da không?", "Do you think there might be a relationship between the new skincare products you're using and your skin rash symptoms?"),
        ("Tuyệt. Hiện tại bạn có đang ở một không gian riêng tư để có thể trao đổi bệnh tình thoải mái không?", "Great. And are you in a confidential place right now where you can speak freely about your condition?"),
        ("Nó nằm ở phía bên trái, quanh vùng tai trái và dọc xuống xương hàm khiến nửa mặt tôi hơi tê.", "Yeah, so again it's the left side, around my left ear and along here, so my jawline is feeling a bit numb."),
        ("Ở vùng giữa ngực. Ngoài ra có kèm theo triệu chứng nào khác không, bạn có bị buồn nôn hay nôn mửa không?", "In the middle of the chest. Okay, and any other symptoms along with that? Have you had any nausea and vomiting?"),
        ("Được rồi, trước khi kết thúc buổi tư vấn, bạn có câu hỏi nào muốn hỏi thêm bác sĩ không?", "All right, before we finish the consultation, did you have any questions that you wanted to ask me?"),
        ("Lịch hẹn khám chuyên khoa của bạn đã được đặt vào lúc 8 giờ sáng thứ Năm tuần này.", "Your specialist appointment has been scheduled for Thursday at 8 a.m. this week."),
        ("Lịch hẹn tái khám và xét nghiệm máu đã được xếp vào lúc 8 giờ 30 sáng thứ Tư.", "The follow-up appointment and blood test have been scheduled for Wednesday at 8:30 a.m."),
        ("Tôi đã đặt chuông báo nhắc lịch hẹn khám nha khoa vào chiều thứ Ba chưa?", "Did I remember to set a reminder alarm for my dental appointment on Tuesday afternoon?"),
        ("Bác sĩ dặn rửa vết thương bằng nước muối sinh lý trước khi quấn băng cố định.", "The doctor advised cleaning the wound with saline before wrapping the fixation bandage."),
        ("Nếu bệnh nhân có dấu hiệu nhồi máu cơ tim cấp, cần gọi xe cấp cứu ngay lập tức.", "If the patient shows signs of acute myocardial infarction, call an ambulance immediately."),
        ("Kết quả chụp CT ngực cho thấy bệnh nhân không bị tràn khí màng phổi.", "The chest CT scan result shows that the patient does not have pneumothorax."),
        ("Anh chỉ nên uống tối đa hai viên giảm đau trong vòng hai mươi bốn giờ.", "You should only take a maximum of two painkiller tablets within twenty-four hours."),
        ("Chị có cảm thấy đau nhói ở ngực trái khi hít thở sâu hoặc khi leo cầu thang bộ không?", "Do you feel a sharp pain in your left chest when breathing deeply or climbing the stairs?"),
        ("Vết thương ở bàn tay cần giữ khô ráo và thay băng cố định mỗi sáng.", "The hand wound needs to be kept dry and the fixation bandage changed every morning."),
        ("Thuốc kháng sinh này cần uống đủ bảy ngày ngay cả khi triệu chứng đã thuyên giảm.", "This antibiotic course must be taken for a full seven days even if symptoms improve."),
        ("Bệnh nhân cho biết cơn đau đầu bắt đầu từ vùng thái dương rồi lan ra sau gáy.", "The patient reported that the headache started at the temple and spread to the back of the neck."),
        ("Trước khi tiêm thuốc cản quang, điều dưỡng sẽ kiểm tra lại tiền sử dị ứng của bạn.", "Before injecting the contrast agent, the nurse will double-check your allergy history."),
        ("Nếu sốt cao trên ba mươi tám độ năm không hạ, chị hãy đưa cháu đến cơ sở y tế gần nhất.", "If the high fever above thirty-eight point five degrees does not subside, please take the child to the nearest clinic."),
        ("Ống hít dự phòng màu nâu cần được sử dụng đều đặn hai lần mỗi ngày vào buổi sáng và tối.", "The brown preventer inhaler needs to be used regularly twice a day in the morning and evening."),
        ("Bạn có nhận thấy nhịp tim đập nhanh bất thường sau khi uống cà phê đặc không?", "Have you noticed an unusually rapid heartbeat after drinking strong coffee?"),
        ("Cảm giác tê bì ở ngón tay thường xuất hiện vào ban đêm hay khi bạn gõ máy tính?", "Does the numbness in your fingers usually happen at night or when you type on a computer?"),
        ("Chúng tôi sẽ gửi kết quả xét nghiệm nước tiểu qua ứng dụng hồ sơ sức khỏe trong chiều nay.", "We will send the urine test results via the health record app this afternoon."),
        ("Bạn vui lòng nhịn ăn sáng ít nhất tám tiếng trước khi lấy mẫu máu xét nghiệm đường huyết.", "Please fast for at least eight hours before having your blood drawn for the glucose test."),
        ("Hiện tại cổ họng tôi rất rát và nuốt nước bọt cũng thấy đau từ tối hôm qua.", "Right now my throat is very sore and even swallowing feels painful since last night."),
        ("Trong gia đình bạn có ai từng mắc bệnh tim mạch hoặc huyết áp cao sớm không?", "Does anyone in your family have a history of early heart disease or high blood pressure?"),
        ("Sau khi uống viên giảm đau khoảng nửa tiếng, cơn đau nửa đầu của tôi đã dịu đi nhiều.", "About half an hour after taking the painkiller tablet, my migraine subsided significantly."),
        ("Bác sĩ khuyên bạn nên uống đủ hai lít nước mỗi ngày để hỗ trợ điều trị nhiễm trùng đường tiết niệu.", "The doctor recommends drinking two liters of water daily to help treat the urinary tract infection."),
        ("Nếu xuất hiện triệu chứng sưng môi hoặc khó thở sau khi uống thuốc, hãy ngừng thuốc ngay.", "If lip swelling or breathing difficulty occurs after taking the medication, stop taking it immediately."),
        ("Cháu bé bị ngã xe đạp trầy đầu gối, tôi cần mua nước muối và băng cố định.", "The child fell off a bicycle and scraped their knee, so I need to buy saline and a fixation bandage."),
        ("Bạn bị ho khan như vậy bao lâu rồi và có kèm theo đờm vào buổi sáng không?", "How long have you had this dry cough, and does it come with phlegm in the morning?"),
        ("Lần gần nhất bạn đo huyết áp tại nhà là khi nào và chỉ số lúc đó là bao nhiêu?", "When was the last time you measured your blood pressure at home, and what was the reading?"),
        ("Tôi thấy mắt phải hơi mờ và nhức mỗi khi nhìn màn hình máy tính quá hai tiếng.", "My right eye feels slightly blurry and aching whenever I look at a computer screen for over two hours."),
        ("Chúng tôi sẽ đặt lịch chụp X-quang khớp vai cho bạn vào sáng thứ Sáu tuần này.", "We will schedule a shoulder X-ray appointment for you on Friday morning this week."),
        ("Bạn có đang dùng thêm loại vitamin hay thực phẩm chức năng nào không kê đơn không?", "Are you currently taking any over-the-counter vitamins or dietary supplements?"),
        ("Cơn đau lưng âm ỉ này khiến tôi không thể ngồi làm việc liên tục quá ba mươi phút.", "This dull back pain prevents me from sitting and working continuously for more than thirty minutes."),
        ("Để tôi kiểm tra lịch trống của bác sĩ nội khoa vào chiều mai cho bạn nhé.", "Let me check the internal medicine doctor's available slots for tomorrow afternoon for you."),
        ("Vâng, đó là toàn bộ triệu chứng của tôi, cảm ơn bác sĩ đã tư vấn rất kỹ.", "Yes, those are all of my symptoms, thank you very much for the thorough consultation."),
        ("Chúc bạn mau bình phục, nếu cần hỗ trợ thêm bạn cứ gọi lại tổng đài y tế nhé.", "Wishing you a speedy recovery, please call our medical helpline again if you need further assistance."),
    ],
    "F3_banking_callcenter_billing": [
        ("Tôi muốn rút tiền mặt bằng thẻ ghi nợ quốc tế tại cây ATM này.", "I'd like to withdraw cash with an international debit card at this ATM."),
        ("Sau khi thanh toán xong thì hóa đơn điện tử gửi trong bao lâu?", "After payment is completed, how long until the electronic invoice is sent?"),
        ("Anh kiểm tra lại mã số thuế của công ty trên hợp đồng giúp tôi nhé.", "Please double-check the company's tax code on the contract for me."),
        ("Tôi vừa chuyển khoản tiền đặt cọc xong, chị kiểm tra tài khoản nhé.", "I have just completed the deposit transfer, please check your account."),
        ("Bên tôi cần bảng báo giá chi tiết cho ba trăm thiết bị văn phòng.", "We need a detailed quotation for three hundred office devices."),
        ("Vậy chúng tôi sẽ chuyển khoản thanh toán hóa đơn của bạn tới Paso Gas. Hôm nay tôi có thể giúp gì thêm cho bạn không?", "So we will send your bill payment to Paso Gas. Is there anything else I can help you with today?"),
        ("Địa chỉ của tôi là số 734 đường Main, thành phố Harper Valley, bang Oregon, mã bưu chính 67297.", "My address is 734 Main Street, Harper Valley, Oregon, postcode 67297."),
        ("Không, đó là tất cả những gì tôi cần hỗ trợ hôm nay. Cảm ơn bạn rất nhiều.", "No, that's all I needed help with today. Thank you very much for your help."),
        ("Xin chào, tên tôi là Patricia Johnson và tôi vừa làm mất thẻ ghi nợ. Ngân hàng có thể cấp lại thẻ mới cho tôi không?", "Hi, my name is Patricia Johnson and I just lost my debit card. Can the bank send me a new one?"),
        ("Tài khoản đó mở được hai năm rồi. Bạn vui lòng đọc dòng đầu tiên của địa chỉ và mã bưu chính để xác minh nhé?", "That account is two years old. Could you tell me the first line of your address and your postcode to verify, please?"),
        ("Xin chào, tên tôi là Michael Wilson. Tôi muốn chuyển năm trăm đô la giữa hai tài khoản của mình.", "Hi, my name is Michael Wilson. I would like to transfer five hundred dollars between my two accounts."),
        ("Xin chào, tên tôi là Elizabeth Rodriguez. Cho tôi hỏi giờ mở cửa của chi nhánh ngân hàng địa phương là khi nào?", "Hi, my name is Elizabeth Rodriguez. What are the opening hours of the local bank branch?"),
        ("Tôi biết hiện giờ bạn đang hơi kẹt tiền mặt, nên bạn không cần phải trả toàn bộ hóa đơn bữa tối đâu.", "I know that you're a little short on cash at the moment, so there's no need for you to pay for the whole dinner bill."),
        ("Được rồi, thông tin đã hoàn tất. Cảm ơn bạn rất nhiều vì sự hỗ trợ nhiệt tình.", "Okay, so that's all set. Thank you so much for your wonderful help."),
        ("Vâng, cảm ơn bạn đã gọi đến tổng đài dịch vụ khách hàng. Chúc bạn một ngày tốt lành.", "All right, thank you for calling customer service. Have a great day."),
        ("Tôi đã đặt phát hành thẻ ghi nợ thay thế cho bạn. Hôm nay tôi có thể giúp gì thêm cho bạn không?", "I've ordered your replacement debit card. Is there anything else I can help you with today?"),
        ("Xin chào, tên tôi là Jane Johnson và tôi muốn kiểm tra số dư tài khoản thanh toán của mình.", "Hi, my name is Jane Johnson and I would like to check my checking account balance."),
        ("Chào buổi sáng. Tôi muốn mở một tài khoản tiết kiệm kỳ hạn sáu tháng. Bạn có thể hướng dẫn thủ tục cho tôi không?", "Good morning. I'd like to open a six-month savings account. Can you tell me how to go about it?"),
        ("Bạn muốn khóa thẻ và phát hành lại thẻ mới, vậy bạn cần thay thế chiếc thẻ nào?", "You want to block and replace a card, so which card would you like to replace?"),
        ("Thẻ ghi nợ mới sẽ được gửi đến địa chỉ đăng ký của bạn trong vòng ba đến năm ngày làm việc.", "The new debit card will be mailed to your registered address within three to five business days."),
        ("Để bảo mật tài khoản, bạn vui lòng xác nhận bốn chữ số cuối của số thẻ tín dụng.", "For account security, please confirm the last four digits of your credit card number."),
        ("Khoản thanh toán tiền điện tháng này của bạn là tám mươi lăm đô la và sẽ đến hạn vào thứ Sáu.", "Your electricity bill payment this month is eighty-five dollars and is due on Friday."),
        ("Chúng tôi đã khóa tạm thời thẻ tín dụng của bạn để ngăn chặn các giao dịch trái phép.", "We have temporarily frozen your credit card to prevent any unauthorized transactions."),
        ("Bạn có muốn đăng ký nhận sao kê tài khoản hằng tháng qua thư điện tử thay vì thư giấy không?", "Would you like to sign up for monthly account statements via email instead of paper mail?"),
        ("Hạn mức rút tiền mặt mỗi ngày của thẻ ghi nợ này là hai mươi triệu đồng.", "The daily cash withdrawal limit for this debit card is twenty million dong."),
        ("Giao dịch chuyển tiền quốc tế thường mất từ một đến hai ngày làm việc để hoàn tất.", "International wire transfers usually take one to two business days to complete."),
        ("Anh vui lòng nhập lại mã PIN trên máy quẹt thẻ để xác nhận thanh toán.", "Please re-enter your PIN on the card terminal to confirm the payment."),
        ("Phí duy trì tài khoản sẽ được miễn hoàn toàn nếu số dư trung bình đạt trên năm trăm đô la.", "The account maintenance fee is completely waived if the average account balance stays above five hundred dollars."),
        ("Tôi thấy có một khoản trừ tiền lạ trong sao kê sáng nay nên muốn yêu cầu tra soát.", "I noticed an unfamiliar charge on my statement this morning and would like to request a dispute check."),
        ("Chị có cần xuất hóa đơn giá trị gia tăng cho đơn hàng thiết bị này không?", "Do you need a value-added tax invoice issued for this equipment order?"),
        ("Mã xác thực một lần đã được gửi về số điện thoại của bạn, vui lòng đọc mã đó giúp tôi.", "A one-time verification code has been sent to your phone number, please read it to me."),
        ("Chi nhánh ngân hàng làm việc từ tám giờ sáng đến bốn giờ rưỡi chiều từ thứ Hai đến thứ Sáu.", "The bank branch is open from eight a.m. to four thirty p.m. from Monday to Friday."),
        ("Tôi muốn đổi năm trăm đô la Mỹ sang tiền mặt nội tệ theo tỷ giá hôm nay.", "I would like to exchange five hundred US dollars into local cash at today's exchange rate."),
        ("Số dư khả dụng hiện tại trong tài khoản tiết kiệm của bạn là bốn nghìn hai trăm đô la.", "The current available balance in your savings account is four thousand two hundred dollars."),
        ("Chúng tôi đã cập nhật mã bưu chính và địa chỉ nhận thư mới trên hệ thống cho bạn.", "We have updated your new postcode and mailing address in the system for you."),
        ("Khoản hoàn tiền sẽ được cộng lại vào thẻ ghi nợ của bạn trong vòng bảy ngày làm việc.", "The refund will be credited back to your debit card within seven business days."),
        ("Nếu bạn quên mật khẩu ngân hàng trực tuyến, tôi có thể gửi đường dẫn đặt lại mật khẩu ngay bây giờ.", "If you forgot your online banking password, I can send you a password reset link right now."),
        ("Anh vui lòng điền đầy đủ họ tên, ngày sinh và mã số thuế vào mẫu đăng ký mở tài khoản.", "Please fill in your full name, date of birth, and tax code on the account opening form."),
        ("Hệ thống báo thẻ của bạn đã hết hạn sử dụng từ tháng trước, bạn có muốn gia hạn thẻ không?", "The system shows your card expired last month, would you like to renew the card?"),
        ("Tôi muốn cài đặt lệnh chuyển tiền tự động hằng tháng để thanh toán tiền thuê nhà.", "I'd like to set up a monthly automatic transfer to pay my rent."),
        ("Lãi suất của gói tài khoản tiết kiệm mười hai tháng hiện tại là năm phẩy năm phần trăm một năm.", "The interest rate for the twelve-month savings account package is currently five point five percent per year."),
        ("Cảm ơn chị đã xác nhận thông tin, giao dịch của chị đã được xử lý thành công.", "Thank you for confirming the details, your transaction has been processed successfully."),
        ("Bạn có muốn kiểm tra thêm lịch sử giao dịch của ba tháng gần nhất không?", "Would you like to check the transaction history for the past three months as well?"),
        ("Để hủy dịch vụ thu hộ tự động, bạn cần xác nhận tên nhà cung cấp dịch vụ điện nước.", "To cancel the automatic bill payment service, you need to confirm the utility provider's name."),
        ("Chứng từ thanh toán và hóa đơn điện tử đã được gửi thẳng vào hộp thư của phòng kế toán.", "The payment receipt and electronic invoice have been sent directly to the accounting department's inbox."),
        ("Xin lỗi vì sự bất tiện này, hệ thống thanh toán thẻ đang bảo trì trong khoảng mười phút.", "Sorry for the inconvenience, the card payment system is undergoing maintenance for about ten minutes."),
        ("Anh có thể thanh toán bằng chuyển khoản ngân hàng hoặc quét mã QR tại quầy thu ngân.", "You can pay by bank transfer or scan the QR code at the cashier counter."),
        ("Tôi muốn nâng hạn mức thanh toán trực tuyến cho thẻ ghi nợ này lên một nghìn đô la.", "I want to increase the online payment limit for this debit card to one thousand dollars."),
        ("Khoản vay mua xe của bạn sẽ đến kỳ thanh toán tiếp theo vào ngày mười lăm tháng này.", "Your auto loan payment is due for its next installment on the fifteenth of this month."),
        ("Nếu không còn yêu cầu nào khác, tôi xin phép kết thúc cuộc gọi tại đây. Chúc bạn một buổi tối vui vẻ.", "If there is nothing else, I will end the call here. Have a wonderful evening."),
        ("Bạn vui lòng giữ máy trong giây lát để tôi chuyển cuộc gọi sang bộ phận hỗ trợ thẻ quốc tế.", "Please hold the line for a moment while I transfer your call to the international card support team."),
        ("Tôi đã nhận được thông báo biến động số dư trên điện thoại ngay sau khi chuyển khoản.", "I received the account balance notification on my phone right after making the transfer."),
        ("Chúng tôi cần bản sao hộ chiếu còn hiệu lực để hoàn tất thủ tục mở tài khoản cho người nước ngoài.", "We need a copy of a valid passport to complete the account opening procedure for foreigners."),
        ("Bảng báo giá này có hiệu lực trong vòng mười bốn ngày kể từ ngày phát hành.", "This quotation is valid for fourteen days from the date of issue."),
        ("Anh vui lòng kiểm tra lại tên người thụ hưởng và số tài khoản trước khi bấm xác nhận.", "Please double-check the beneficiary name and account number before pressing confirm."),
        ("Tôi chỉ còn đúng chín trăm yên tiền mặt ở đây, cửa hàng có nhận thanh toán kết hợp thẻ không?", "I only have 900 yen in cash here, does the store accept split payment with a card?"),
        ("Hóa đơn tiền khí đốt tháng tư của gia đình bạn đã được thanh toán đầy đủ.", "Your family's April gas bill has been paid in full."),
        ("Bạn có thể kích hoạt thẻ ghi nợ mới ngay trên ứng dụng di động mà không cần ra quầy.", "You can activate your new debit card right on the mobile app without visiting a branch."),
        ("Mọi thông tin cá nhân và số dư tài khoản của khách hàng đều được bảo mật tuyệt đối.", "All customer personal information and account balances are kept strictly confidential."),
        ("Được rồi, tôi đã ghi nhận yêu cầu hoàn phí thường niên cho thẻ của bạn.", "All right, I have logged the annual fee waiver request for your card."),
    ],
    "F4_smart_assistant_iot_weather": [
        ("Chỉ phát những bài nhạc cũ được phát hành trong khoảng năm 1990 đến năm 2000.", "Play only old music released between the year 1990 and 2000."),
        ("Chỉ phát danh sách nhạc không lời nhẹ nhàng để tôi tập trung làm việc trong hai tiếng.", "Play only soft instrumental music for two hours so I can focus on my work."),
        ("Tôi đã nhớ đặt chuông báo nhắc cho lịch hẹn khám bác sĩ vào sáng mai chưa?", "Did I remember to set a reminder alarm for my doctor's appointment tomorrow morning?"),
        ("Hãy nhớ rằng tôi đã đặt bánh kem cho bữa tiệc sinh nhật tối nay, vui lòng báo lại tình trạng đơn hàng.", "Remember, I've ordered a birthday cake for tonight's party. Let me know the order status, please."),
        ("Nhiệt độ chiều nay sẽ giữ nguyên như hiện tại hay trời sẽ trở lạnh hơn vào tối muộn?", "Will the temperature this afternoon stay about the same or is it going to get colder late tonight?"),
        ("Nếu có mười bước đơn giản để quản lý tài chính cá nhân hiệu quả thì đó là những bước nào?", "If there were 10 easy steps to manage personal finances effectively, what would they be?"),
        ("Tôi cần bạn thêm việc dắt chó đi dạo lúc năm giờ chiều vào danh sách việc cần làm.", "I need you to put walk the dog at five p.m. on my to-do list."),
        ("Tôi cần đun sôi nước và luộc trứng lòng đào trong bao nhiêu phút?", "How many minutes do I have to boil water and cook a soft-boiled egg?"),
        ("Hãy cho tôi biết thông tin chi tiết về hồ sơ mạng xã hội của tôi, bao gồm tổng số người theo dõi mới.", "Give me details of my social media profile including the total number of new followers."),
        ("Chỉ để xác nhận lại, bạn đã đặt chuông báo thức kêu vào lúc 7 giờ 30 sáng mai đúng không?", "Just to confirm, you set the alarm to go off at 7:30 tomorrow morning, right?"),
        ("Hãy cho tôi biết nhiệt độ ngoài trời tại thành phố của chúng ta lúc 12 giờ trưa nay là bao nhiêu.", "Tell me what was the outdoor temperature in our city at 12 p.m. today."),
        ("Hãy đăng một trạng thái mới lên Facebook với nội dung rằng tôi đang tận hưởng kỳ nghỉ cuối tuần tuyệt vời.", "Post a new status on Facebook saying that I am enjoying a wonderful weekend getaway."),
        ("Tôi có thể xem bản tóm tắt nhanh về những tin tức công nghệ đang diễn ra sáng nay không?", "Can I get a quick recap of what is going on with technology news this morning?"),
        ("Hãy chuyển đổi khung giờ 23 giờ 30 từ múi giờ GMT+4:30 sang múi giờ GMT+2:00 giúp tôi.", "Convert 23:30 from time zone GMT+4:30 to GMT+2:00 for me."),
        ("Có vẻ trời sắp mưa to, hôm nay tôi sẽ cần mang theo ô khi đi làm.", "It looks like heavy rain is coming, and I'm going to need to bring an umbrella to work today."),
        ("Bạn có thể hiển thị lời bài hát của bản nhạc đang phát trên màn hình được không?", "Is it possible for you to display the lyrics of the song currently playing on the screen?"),
        ("Ai đã gửi tin nhắn hoặc nhắc đến tên tôi trên mạng xã hội trong hai giờ qua?", "Who has written to me or mentioned my name on social media in the past two hours?"),
        ("Hãy bật chế độ im lặng trên điện thoại cho đến khi tôi tan làm về nhà lúc sáu giờ tối.", "Turn quiet mode on for my phone until I'm home from work at six p.m."),
        ("Hãy xóa danh sách những liên hệ có tên bắt đầu bằng chữ M trong danh bạ cũ của tôi.", "Remove the list of contacts starting from letter M in my old contact list."),
        ("Google ơi, phòng khách hơi bẩn, bạn có thể bật máy hút bụi tự động ngay bây giờ được không?", "Google, the living room is a bit dusty, can you turn on the robot vacuum cleaner right now?"),
        ("Hãy đặt hẹn giờ đếm ngược mười lăm phút cho món cá nướng trong lò nhé.", "Please set a fifteen-minute countdown timer for the grilled fish in the oven."),
        ("Hãy giảm độ sáng đèn phòng ngủ xuống hai mươi phần trăm và bật nhạc ru ngủ.", "Dim the bedroom lights to twenty percent and play some sleep music."),
        ("Thời tiết cuối tuần này ở Đà Nẵng có nắng đẹp để đi dạo biển không?", "Will the weather in Da Nang this weekend be sunny enough for a beach walk?"),
        ("Hãy nhắc tôi gọi điện cho nhà cung cấp lúc ba giờ chiều thứ Tư.", "Please remind me to call the supplier at three p.m. on Wednesday."),
        ("Chuyển đổi năm mươi dặm một giờ sang đơn vị ki lô mét một giờ là bao nhiêu?", "What is fifty miles per hour converted into kilometers per hour?"),
        ("Hãy đọc to ba thư điện tử mới nhất vừa gửi đến hộp thư công việc của tôi.", "Read aloud the three latest emails that just arrived in my work inbox."),
        ("Bật điều hòa phòng làm việc ở mức hai mươi lăm độ C trước khi tôi về đến nhà.", "Turn on the study room air conditioner to twenty-five degrees Celsius before I get home."),
        ("Kiểm tra giúp tôi xem cửa gara ô tô đã được khóa kỹ chưa.", "Please check for me whether the garage door has been locked securely."),
        ("Thêm sữa tươi, bánh mì nguyên cám và sáu quả trứng vào danh sách mua sắm cuối tuần.", "Add fresh milk, whole wheat bread, and six eggs to my weekend shopping list."),
        ("Hủy tất cả các báo thức buổi sáng vào ngày Chủ nhật tuần này giúp tôi.", "Cancel all morning alarms for this Sunday for me."),
        ("Phát tập mới nhất của chương trình podcast về sức khỏe từ điểm tôi đã dừng hôm qua.", "Play the latest episode of the health podcast from where I left off yesterday."),
        ("Lịch trình làm việc sáng thứ Hai của tôi có cuộc họp nào trước mười giờ không?", "Does my Monday morning schedule have any meetings before ten o'clock?"),
        ("Hãy tìm đường đi ngắn nhất tránh kẹt xe từ đây đến sân bay quốc tế.", "Find the shortest traffic-free route from here to the international airport."),
        ("Mức tiêu thụ điện của máy sưởi này là bao nhiêu oát một giờ?", "What is the power consumption of this heater in watts per hour?"),
        ("Tắt tất cả đèn ở tầng một nhưng giữ nguyên đèn hành lang cầu thang bộ.", "Turn off all lights on the first floor but keep the hallway stairs light on."),
        ("Nhắc tôi uống một viên vitamin sau bữa ăn sáng lúc tám giờ mỗi ngày.", "Remind me to take one vitamin tablet after breakfast at eight o'clock every day."),
        ("Hôm nay chỉ số chất lượng không khí ngoài trời ở mức nào, có cần đeo khẩu trang không?", "What is the outdoor air quality index today, and do I need to wear a mask?"),
        ("Chuyển cuộc gọi đến sang hộp thư thoại khi tôi đang trong cuộc họp trực tuyến.", "Forward incoming calls to voicemail while I am in the online meeting."),
        ("Tăng âm lượng loa thông minh lên mức sáu để mọi người trong phòng nghe rõ.", "Turn the smart speaker volume up to level six so everyone in the room can hear clearly."),
        ("Dịch câu tiếng Việt này sang tiếng Anh và đọc chậm lại cho tôi nghe nhé.", "Translate this Vietnamese sentence into English and read it back to me slowly."),
        ("Có bao nhiêu tin nhắn chưa đọc trong nhóm làm việc của dự án sáng nay?", "How many unread messages are there in the project work group this morning?"),
        ("Đặt lịch dọn dẹp tự động cho máy hút bụi vào lúc mười giờ sáng thứ Ba và thứ Năm.", "Schedule automatic cleaning for the vacuum cleaner at ten a.m. on Tuesday and Thursday."),
        ("Cho tôi biết tỷ giá quy đổi từ đô la Mỹ sang đồng Việt Nam hôm nay.", "Tell me today's exchange rate from US dollars to Vietnamese dong."),
        ("Khi nào bộ phim tài liệu tiếp theo bắt đầu chiếu trên kênh số bốn?", "When does the next documentary start playing on channel four?"),
        ("Lưu địa chỉ quán cà phê này vào danh sách các địa điểm yêu thích của tôi.", "Save this coffee shop address to my list of favorite places."),
        ("Kiểm tra dung lượng pin còn lại của tai nghe không dây bên trái và bên phải.", "Check the remaining battery level of the left and right wireless headphones."),
        ("Báo cho tôi biết ngay khi kiện hàng có mã theo dõi này được giao đến sảnh.", "Notify me as soon as the package with this tracking code is delivered to the lobby."),
        ("Lùi lịch hẹn tập thể dục chiều nay sang sáu giờ rưỡi tối giúp tôi.", "Push my workout appointment this afternoon back to six thirty p.m. for me."),
        ("Mở ứng dụng bản đồ và tìm hiệu thuốc gần nhất còn mở cửa sau chín giờ tối.", "Open the maps app and find the nearest pharmacy still open after nine p.m."),
        ("Gửi tin nhắn cho đồng nghiệp báo rằng tôi sẽ đến phòng họp muộn năm phút.", "Send a text message to my colleague saying I will arrive at the meeting room five minutes late."),
        ("Tạo một thư mục mới tên là biên bản cuộc họp tháng mười trên ổ đĩa dùng chung.", "Create a new folder named October meeting minutes on the shared drive."),
        ("Phát các bản nhạc giao hưởng cổ điển được thu âm trong thập niên 1980.", "Play classical symphony music recorded during the 1980s."),
        ("Đặt chuông báo thức dự phòng lúc sáu giờ mười lăm phút sáng thứ Sáu.", "Set a backup alarm for six fifteen a.m. on Friday."),
        ("Thời gian di chuyển bằng tàu điện từ trạm này đến khu phố cổ mất bao lâu?", "How long is the train ride from this station to the old quarter?"),
        ("Bật chế độ tiết kiệm pin cho thiết bị cho đến khi tôi cắm sạc.", "Turn on battery saver mode for the device until I plug in the charger."),
    ],
    "F5_shopping_delivery_dining": [
        ("Khoảng bao lâu nữa thì có đồ uống và bánh ngọt của bàn tôi?", "How long until the drinks and pastries for my table are ready?"),
        ("Anh có cần mua thêm dây cáp sạc nhanh cho máy này không?", "Do you need to buy an extra fast-charging cable for this device?"),
        ("Chị muốn xem dòng máy ảnh cơ bản hay dòng máy chuyên nghiệp?", "Would you like to see a basic camera model or a professional one?"),
        ("Tôi mới mua chiếc tai nghe này ba ngày trước, nhưng tai bên trái bị mất tiếng hoàn toàn.", "I bought these headphones three days ago, but there is no sound at all from the left side."),
        ("Anh còn giữ hóa đơn mua hàng và phiếu bảo hành chính hãng không?", "Do you still have the purchase receipt and the official warranty card?"),
        ("Tôi cần nhận toàn bộ lô hàng này trước mười một giờ trưa mai.", "I need to receive this entire batch of goods before eleven o'clock tomorrow noon."),
        ("Ở cuối phố có một quán ăn gia đình nhỏ, các món nấu rất vừa miệng và dễ ăn.", "At the end of the street there's a small family-run restaurant, the dishes are very tasty and easy to eat."),
        ("Tôi thấy phần cổ áo và vai của chiếc sơ mi này hơi chật một chút.", "I feel the collar and shoulder section of this shirt are a bit tight."),
        ("Chị muốn dùng cà phê tại quán hay đóng cốc mang đi?", "Will you have your coffee here at the shop or take it to go?"),
        ("Cho tôi một ly trà đào cam sả ít đá và đừng thêm đường giúp tôi nhé.", "Please give me a peach lemongrass tea with less ice and don't add sugar for me."),
        ("Chị có cần nhân viên gói riêng từng hộp quà kèm thiệp chúc mừng không?", "Do you need the staff to wrap each gift box separately with a greeting card?"),
        ("Thời gian giao kiện hàng đợt đầu tiên tới kho là khi nào?", "When is the first batch of the shipment due to be delivered to the warehouse?"),
        ("Bên tôi muốn chia đơn hàng thành ba đợt giao, vì kho hiện tại không đủ chỗ chứa toàn bộ cùng lúc.", "We'd like to split the order into three delivery batches, since our warehouse cannot hold all the goods at once."),
        ("Có, tôi lấy thêm hai viên pin dự phòng cho máy ảnh.", "Yes, I'll add two spare batteries for the camera."),
        ("Được, nhờ tài xế giao hàng gọi điện trước khi đến mười lăm phút nhé.", "Okay, please ask the delivery driver to call fifteen minutes before arriving."),
        ("Anh muốn bên vận chuyển giao hàng đến trước mấy giờ chiều nay?", "Before what time this afternoon would you like the courier to deliver it?"),
        ("Chị gửi vị trí định vị chính xác trên bản đồ giúp tôi để tài xế dễ tìm.", "Please send me your exact pin location on the map so the driver can find it easily."),
        ("Củ sạc nhanh này hỗ trợ công suất tối đa sáu mươi lăm oát.", "This fast charger adapter supports a maximum power of sixty-five watts."),
        ("Cho tôi thử chiếc áo khoác màu xám này ở cỡ lớn hơn được không?", "Could I try this grey jacket in a larger size?"),
        ("Tôi muốn lấy mã theo dõi vận đơn để kiểm tra hành trình giao hàng nhé.", "I'd like to get the shipment tracking code to check the delivery progress."),
        ("Anh có muốn mua thêm một phần bắp rang bơ và nước ngọt trước khi vào rạp không?", "Would you like to buy some buttered popcorn and a soft drink before entering the theater?"),
        ("Tôi đang đứng ngay trước cửa hàng tiện lợi hai mươi bốn giờ, cạnh quán cà phê màu xanh.", "I am standing right in front of the 24-hour convenience store, next to the blue café."),
        ("Địa chỉ nhận hàng đúng là tòa nhà bên cạnh, nhưng nhân viên giao hàng đang đứng nhầm ở ngã ba đầu đường.", "The correct delivery address is the building next door, but the delivery person is mistakenly waiting at the street corner."),
        ("Mẫu máy tính bảng này đang được giảm giá hai mươi phần trăm trong tuần lễ khuyến mãi.", "This tablet model is twenty percent off during the promotion week."),
        ("Một món khai vị đang được mang ra, còn món chính cần chờ thêm khoảng năm phút nữa.", "One appetizer is on its way out, and the main dish will take another five minutes."),
        ("Hiện tại tôi đang làm chủ một nhà hàng nhỏ, cụ thể là một tiệm sushi ở trung tâm.", "I currently work as a small restaurant owner, so I own a sushi shop downtown."),
        ("Chúng ta thực sự quá may mắn khi lấy được chiếc bàn trống cuối cùng cho hai người mà không cần đặt trước.", "We really were lucky to get the last available table for two without even having a reservation."),
        ("Thôi nào, tôi sẵn sàng đi ăn tối rồi. Bạn cứ chạy vào nhà hàng đặt món trước, tôi ghé qua phòng vệ sinh một lát.", "Oh well, I'm ready to eat dinner. If you head into the restaurant to order first, I can stop by the restroom quickly."),
        ("Nhưng trong ví tôi chỉ còn đúng 900 yên tiền mặt, anh có thể bớt cho tôi còn 900 yên được không?", "But I only have 900 yen in cash in my wallet here. Can you let it go for 900 yen?"),
        ("Tôi đã từng ăn thử rồi, nhưng món cá hấp ở nhà hàng đó nấu chưa chín kỹ và nêm quá mặn.", "Yes I have tried it, but the steamed fish at that restaurant is not well done and is way too salty."),
        ("Nếu sản phẩm có lỗi từ nhà sản xuất trong bảy ngày đầu, anh sẽ được đổi máy mới hoàn toàn.", "If the product has a manufacturing defect within the first seven days, you will get a brand-new replacement."),
        ("Phòng thử đồ nằm ở góc bên trái phía sau quầy thu ngân chị nhé.", "The fitting room is located in the left corner behind the cashier counter."),
        ("Đơn hàng của chị đã xuất kho sáng nay và dự kiến sẽ giao trước bốn giờ chiều.", "Your order left the warehouse this morning and is expected to be delivered before four p.m."),
        ("Cho tôi gọi thêm một phần cơm chiên hải sản không cay và hai chai nước suối.", "Please bring me an extra portion of non-spicy seafood fried rice and two bottles of mineral water."),
        ("Mẫu giày thể thao này hiện đã hết cỡ bốn mươi hai ở cửa hàng, anh có muốn đặt chuyển từ chi nhánh khác về không?", "This sneaker model is currently out of size forty-two in store, would you like us to order it from another branch?"),
        ("Pin của mẫu loa di động này có thể phát nhạc liên tục trong mười hai tiếng sau khi sạc đầy.", "The battery of this portable speaker can play music continuously for twelve hours after a full charge."),
        ("Anh vui lòng kiểm tra kỹ màn hình và các phụ kiện đi kèm trong hộp trước khi rời quầy.", "Please carefully inspect the screen and included accessories in the box before leaving the counter."),
        ("Chúng tôi miễn phí giao hàng tận nơi cho mọi đơn hàng trong bán kính năm ki lô mét.", "We offer free home delivery for all orders within a five-kilometer radius."),
        ("Nếu không có người ở nhà nhận hàng, bưu tá sẽ gửi kiện hàng tại tủ đồ thông minh ở tầng trệt.", "If no one is home to receive the package, the courier will leave it in the smart locker on the ground floor."),
        ("Món súp nấm hôm nay hơi nguội, nhờ bạn hâm nóng lại giúp bàn chúng tôi nhé.", "Today's mushroom soup is a bit cold, could you please warm it up again for our table?"),
        ("Quán cà phê của chúng tôi mở cửa từ sáu giờ rưỡi sáng đến mười giờ rưỡi tối hằng ngày.", "Our coffee shop is open from six thirty in the morning until ten thirty at night every day."),
        ("Chị có thẻ thành viên của siêu thị không để tôi tích điểm cho đơn hàng này?", "Do you have a supermarket membership card so I can add reward points for this purchase?"),
        ("Chiếc quần âu này vừa lưng nhưng ống quần hơi dài, cửa hàng có hỗ trợ cắt gấu miễn phí không?", "These dress trousers fit at the waist, but the legs are a bit long. Does the store offer free hemming?"),
        ("Tôi muốn đổi sang loại cáp sạc dài hai mét có bọc dù chống đứt.", "I'd like to exchange this for a two-meter braided charging cable."),
        ("Tất cả các mặt hàng trên kệ giảm giá năm mươi phần trăm đều không áp dụng đổi trả.", "All items on the fifty percent discount rack are final sale and non-refundable."),
        ("Bàn đặt trước của anh Nguyễn Văn Nam gồm sáu người đã được chuẩn bị ở khu vực sân vườn.", "The reserved table for six under Mr. Nguyen Van Nam has been prepared in the garden area."),
        ("Anh giữ lại mã theo dõi này để tra cứu thời gian bưu kiện đến bưu cục địa phương.", "Please keep this tracking code to check when the parcel arrives at your local post office."),
        ("Cửa hàng điện máy sẽ cử kỹ thuật viên đến lắp đặt máy giặt cho gia đình chị vào sáng thứ Bảy.", "The electronics store will send a technician to install the washing machine for your family on Saturday morning."),
        ("Thùng hàng này chứa đồ thủy tinh dễ vỡ nên nhờ bên vận chuyển nhẹ tay giúp tôi.", "This box contains fragile glassware, so please ask the shipping team to handle it with care."),
        ("Tôi vừa đặt hai suất ăn trưa qua ứng dụng, khoảng hai mươi lăm phút nữa tài xế sẽ giao tới cổng.", "I just ordered two lunch sets via the app, and the driver will deliver them to the gate in about twenty-five minutes."),
        ("Nếu chị mua trọn bộ máy ảnh kèm ống kính hôm nay thì sẽ được tặng thêm thẻ nhớ sáu mươi tư ghi.", "If you buy the full camera kit with the lens today, you will receive a free 64-gigabyte memory card."),
        ("Cho tôi thanh toán hóa đơn bàn số tám, chúng tôi muốn chia đều tiền cho bốn người.", "Could we have the bill for table eight, please? We'd like to split the payment evenly four ways."),
        ("Rau củ hữu cơ mới được nhập về sáng sớm nay nên rất tươi, chị chọn thoải mái nhé.", "The organic vegetables were freshly delivered early this morning, so please feel free to choose."),
        ("Anh kiểm tra xem phiếu bảo hành đã được đóng dấu mộc đỏ của cửa hàng chưa nhé.", "Please check whether the warranty card has been stamped with the store's official red seal."),
        ("Tôi đứng đợi ở sảnh tòa nhà văn phòng số mười tám, đối diện trạm xe buýt.", "I'm waiting in the lobby of office building number eighteen, right across from the bus stop."),
        ("Món bò bít tết của anh dùng kèm sốt tiêu đen hay sốt nấm kem ạ?", "Would you like your beef steak served with black pepper sauce or creamy mushroom sauce?"),
        ("Chúng tôi đã đóng gói riêng các món có nước súp để không bị đổ trong quá trình giao hàng.", "We have packed the soup dishes separately so they won't spill during delivery."),
        ("Công suất tiêu thụ điện của chiếc nồi chiên không dầu này là một nghìn năm trăm oát.", "The power consumption of this air fryer is one thousand five hundred watts."),
        ("Được rồi, tôi sẽ lấy chiếc áo sơ mi màu trắng cỡ lớn này và thanh toán bằng thẻ.", "Okay, I'll take this large white shirt and pay by card."),
        ("Cảm ơn anh, khi nào kiện hàng đợt hai về tới kho tôi sẽ báo anh ngay.", "Thank you, as soon as the second shipment arrives at the warehouse, I will notify you right away."),
    ],
    "F6_office_meeting_product_design": [
        ("Anh có thể giải thích lại quy trình đó chậm hơn một chút được không?", "Could you explain that procedure again a little more slowly?"),
        ("Hạn cuối để nộp bản thiết kế giao diện là chiều thứ Sáu đúng không?", "The deadline to submit the interface design is Friday afternoon, right?"),
        ("Nếu việc kiểm thử bị chậm thêm thì buổi trình bày sản phẩm tuần tới có bị ảnh hưởng không?", "If testing is delayed further, will next week's product presentation session be affected?"),
        ("Quầy lễ tân bên phải sảnh hội nghị sẽ in thẻ đeo cho các đại biểu.", "The reception counter on the right of the conference hall will print badges for delegates."),
        ("Anh vui lòng kiểm tra micro và thử âm thanh một chút trước khi buổi họp bắt đầu nhé.", "Please check the microphone and test the audio for a moment before the meeting starts."),
        ("Tôi sẽ gửi lại đường dẫn cuộc họp trực tuyến vào nhóm làm việc ngay bây giờ.", "I'll resend the online meeting link to the work group right now."),
        ("Vậy sau khi tổng hợp xong thì tôi nên gửi bản báo cáo này cho ai?", "Who should I send this report to after I finish compiling it, then?"),
        ("Anh tham dự hội thảo công nghệ thường niên này lần đầu tiên phải không?", "Is this your first time attending this annual technology conference?"),
        ("Tôi cần thêm dung lượng mạng tốc độ cao để gọi video với khách hàng và xem bản đồ.", "I need extra high-speed mobile data to make video calls with clients and check maps."),
        ("Các tiêu chí đánh giá chính cho vòng nghiệm thu dự án này là gì?", "What are the main evaluation criteria for this project acceptance round?"),
        ("Phần cam kết hỗ trợ kỹ thuật cần ghi rõ hơn, đặc biệt là thời gian phản hồi khi hệ thống gặp lỗi nghiêm trọng.", "The technical support commitment section needs to be specified clearer, especially the response time when critical system errors occur."),
        ("Diễn giả chính của phiên sáng đang trao đổi với khách mời ở khu giao lưu.", "The keynote speaker from the morning session is talking with guests in the networking area."),
        ("Tôi vẫn chưa nhận được thư xác nhận đăng ký tham gia hội thảo trong hộp thư đến.", "I still haven't received the workshop registration confirmation email in my inbox."),
        ("Tạm thời chưa thay đổi, nhưng chúng ta cần bộ phận nghiệp vụ xác nhận lại công thức tính.", "No changes for now, but we need the business team to confirm the calculation formula."),
        ("Tiến độ phát triển phần mềm của tuần này đang chậm hơn kế hoạch ban đầu một chút.", "This week's software development progress is running slightly behind the original schedule."),
        ("Tôi vẫn chưa hiểu rõ ví dụ minh họa thứ hai trong tài liệu hướng dẫn lắm.", "I still don't quite understand the second illustrative example in the manual."),
        ("Hiện tại anh đang công tác và làm việc chuyên sâu trong lĩnh vực nào?", "What professional field do you currently work and specialize in?"),
        ("Sự bất tiện lớn nhất mà người dùng gặp phải, như bạn đã nêu trước đó, là điều khiển từ xa rất hay bị thất lạc trong phòng khách.", "The biggest frustration that users found, something that you mentioned earlier, is that remote controls are often lost in the living room."),
        ("Công việc tại dự án hiện tại hơi căng thẳng một chút vì tôi đang phải xử lý nhiều đầu việc cùng lúc.", "Work on the project is a bit stressful at the moment because I've got a lot going on at once."),
        ("Dù không thể nói mọi quy trình ở đó đều hoàn hảo, tôi vẫn rất trân trọng những cơ hội phát triển mà công ty đã trao cho mình.", "Although I could not say that every process there is perfect, I still very much appreciate the growth opportunities the company has given me."),
        ("Có ai khác muốn tổng hợp bản thuyết trình không? Thực ra tôi vẫn có thể gom lại giúp, bạn cứ đưa phần nội dung của bạn vào tệp này nhé.", "Did someone else want to put the presentation together? Actually, I can still put it together if you want, just add your sections into this file."),
        ("Cảm ơn mọi người đã tham dự, tôi sẽ gửi biên bản cuộc họp và vui lòng tải toàn bộ tài liệu lên thư mục dùng chung nhé.", "So thanks for coming and I'll send you the minutes of meeting, and please upload all your documents to the shared folder."),
        ("Được rồi, bây giờ tôi sẽ đọc to bản mô tả yêu cầu để cả nhóm cùng nắm rõ những việc cần thực hiện.", "Okay, I'm going to read out the requirements text now, so the whole team understands what we are supposed to do."),
        ("Điều đáng chú ý là người dùng rất quan tâm đến các bản nâng cấp điện thoại di động, hầu như tháng nào cũng có một mẫu mới ra mắt.", "The surprising thing is that users pay a lot of attention to mobile phone upgrades, like every month you see a new model launch."),
        ("Tính dễ sử dụng luôn là ưu tiên hàng đầu, qua sơ đồ trên bảng trắng chúng ta thấy mẫu điều khiển này rất trực quan.", "Ease of use has always been a top priority, and from the diagram on the whiteboard we can see that this remote is very intuitive to use."),
        ("Một số quản lý có thể châm chước quy định đôi chút, nhưng trưởng phòng của tôi luôn tuân thủ quy trình một cách tuyệt đối.", "Some managers will bend the rules a bit sometimes, but my department head always follows the procedures to a T."),
        ("Để nếu người dùng không muốn dùng tính năng nhận diện giọng nói, họ chỉ cần tắt nút đó đi để tránh điều khiển tự động nhảy kênh.", "So that if the user doesn't want to use the voice recognition feature, they can just turn it off so the remote control doesn't accidentally change channels."),
        ("Quản lý bảo tôi có thể về sớm hôm nay hoặc để dành nghỉ trưa dài hơn vào một ngày khác trong tuần.", "My manager told me that I could go home early today or save it for a longer lunch break another day this week."),
        ("Vị trí nút bấm đó khá mỏi tay vì ngón cái phải rướn lên, nên nhóm thiết kế đã uốn cong phần thân máy như thế này.", "That button placement is quite strenuous because your thumb is slightly stretched up, so the design team curved the body up like this."),
        ("Hình ảnh phác thảo này sẽ giúp bạn hình dung rõ hơn về kiểu dáng và cảm giác cầm nắm của thiết bị điều khiển mới.", "This concept image will give you a clearer impression of the look and feel that the new remote control should have."),
        ("Kích thước vỏ máy không nên quá to, nhưng chúng ta cũng không thể thu nhỏ quá mức vì bo mạch phải tích hợp nhiều chức năng.", "The casing shouldn't be too big, but I don't think we can make it too small either, because it has to integrate a lot of functions."),
        ("Vì vậy tôi nghĩ giải pháp tốt nhất là đồng bộ thời điểm ra mắt thiết bị đã qua thử nghiệm người dùng với sự kiện triển lãm mùa thu.", "So I think what we need to do is synchronize the launch of our user-tested device with the autumn exhibition event."),
        ("Chúng tôi cần hoàn thiện tài liệu hướng dẫn tích hợp API trước buổi họp kiểm duyệt chiều thứ Tư.", "We need to finalize the API integration documentation before Wednesday afternoon's review meeting."),
        ("Nếu máy chiếu trong phòng họp số ba không nhận tín hiệu, anh hãy thử đổi sang cổng kết nối HDMI dự phòng.", "If the projector in meeting room three detects no signal, please try switching to the backup HDMI port."),
        ("Bản cập nhật phần mềm phiên bản hai chấm một sẽ khắc phục triệt để lỗi tràn bộ nhớ khi xử lý tệp âm thanh dài.", "Software update version two point one will completely fix the memory overflow bug when processing long audio files."),
        ("Mời các thành viên bật camera và tắt tiếng micro khi không phát biểu để đảm bảo chất lượng đường truyền.", "Please turn on your cameras and mute your microphones when not speaking to ensure connection quality."),
        ("Chúng ta còn khoảng mười phút cho phần hỏi đáp trước khi chuyển sang nội dung ngân sách quý tới.", "We have about ten minutes left for the Q&A session before moving on to next quarter's budget."),
        ("Bảng phân công nhiệm vụ chi tiết đã được ghim ở đầu kênh trao đổi của nhóm kỹ thuật.", "The detailed task assignment sheet has been pinned at the top of the engineering team's chat channel."),
        ("Anh vui lòng gửi bản tóm tắt ba trang này cho ban giám đốc trước chín giờ sáng mai.", "Please send this three-page executive summary to the board of directors before nine o'clock tomorrow morning."),
        ("Tốc độ phản hồi trung bình của mô hình mới đã giảm xuống dưới bốn trăm mi li giây trên mỗi câu.", "The average response latency of the new model has dropped below four hundred milliseconds per sentence."),
        ("Chúng tôi đề xuất thử nghiệm giao diện mới trên nhóm một trăm người dùng nội bộ trước khi phát hành rộng rãi.", "We propose testing the new interface with a group of one hundred internal users before a wide release."),
        ("Nếu bạn không nghe rõ âm thanh từ phòng họp chính, vui lòng báo ngay trong khung trò chuyện nhé.", "If you cannot hear the audio clearly from the main conference room, please let us know in the chat box right away."),
        ("Tất cả mã nguồn của phiên bản thử nghiệm cần được đóng băng trước năm giờ chiều thứ Năm.", "All source code for the release candidate must be frozen before five p.m. on Thursday."),
        ("Bộ phận kiểm thử chất lượng đã phát hiện hai lỗi hiển thị trên màn hình điện thoại cỡ nhỏ.", "The quality assurance team found two display bugs on small mobile phone screens."),
        ("Chúng ta nên ưu tiên tối ưu độ chính xác của thuật toán dịch trước khi bổ sung thêm tính năng phụ.", "We should prioritize optimizing the translation algorithm's accuracy before adding secondary features."),
        ("Anh có thể chia sẻ màn hình để cả nhóm cùng xem biểu đồ so sánh kết quả thử nghiệm được không?", "Could you share your screen so the whole team can view the benchmark comparison chart together?"),
        ("Tài liệu thiết kế kỹ thuật đã được phê duyệt, nhóm phát triển có thể bắt đầu triển khai từ sáng thứ Hai.", "The technical design document has been approved, so the development team can start implementation on Monday morning."),
        ("Hội thảo buổi chiều sẽ bắt đầu lúc một giờ rưỡi tại hội trường lớn tầng hai.", "The afternoon workshop will begin at one thirty in the grand auditorium on the second floor."),
        ("Nhờ bạn ghi chú lại các ý kiến đóng góp của khách hàng để đưa vào biên bản cuộc họp hôm nay.", "Please take notes of the client feedback so we can include them in today's minutes of meeting."),
        ("Chúng tôi đã chuẩn bị sẵn bản sao lưu dữ liệu phòng trường hợp máy chủ chính gặp sự cố.", "We have prepared a full data backup in case the primary server encounters an outage."),
        ("Thời lượng trình bày của mỗi nhóm chỉ giới hạn trong mười lăm phút, sau đó là năm phút phản biện.", "Each team's presentation time is strictly limited to fifteen minutes, followed by five minutes of Q&A."),
        ("Anh kiểm tra lại quyền truy cập thư mục dùng chung giúp tôi, vì có hai thành viên mới chưa mở được tệp.", "Please check the access permissions for the shared folder for me, as two new members still cannot open the files."),
        ("Theo tiêu chí đánh giá của ban tổ chức, giải pháp cần đảm bảo cả tốc độ xử lý lẫn độ an toàn thông tin.", "According to the organizers' evaluation criteria, the solution must ensure both processing speed and data safety."),
        ("Tôi sẽ ở lại phòng họp thêm khoảng nửa tiếng để hỗ trợ các bạn cài đặt môi trường thử nghiệm.", "I'll stay in the meeting room for about half an hour longer to help you set up the testing environment."),
        ("Nếu không ai còn câu hỏi nào khác, chúng ta kết thúc buổi họp giao ban tuần tại đây nhé.", "If no one has any further questions, let's wrap up our weekly stand-up meeting here."),
        ("Được, tôi sẽ cập nhật lại số liệu vào bảng tính và gửi lại cho chị trước ba giờ chiều.", "Okay, I'll update the figures in the spreadsheet and send it back to you before three o'clock."),
        ("Cảm ơn anh đã hỗ trợ khắc phục sự cố mạng kịp thời cho buổi thuyết trình sáng nay.", "Thank you for helping resolve the network issue in time for this morning's presentation."),
        ("Bạn vui lòng điền phiếu khảo sát đánh giá chất lượng sự kiện trước khi rời hội trường nhé.", "Please fill in the event quality feedback survey before leaving the auditorium."),
        ("Chúng ta cần thống nhất định dạng dữ liệu đầu vào giữa nhóm nhận dạng giọng nói và nhóm dịch máy.", "We need to standardize the input data format between the speech recognition team and the machine translation team."),
        ("Bản kế hoạch triển khai chi tiết đã sẵn sàng, hẹn gặp lại mọi người trong buổi tổng duyệt ngày mai.", "The detailed rollout plan is ready, see everyone again at tomorrow's final rehearsal."),
    ],
}


def main() -> None:
    out_dir = REPO_ROOT / "data" / "phase3_expanded"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Load all protected validation/test sets to verify 100% zero overlap
    protected_norms: set[str] = set()
    protected_files = [
        REPO_ROOT / "data" / "phase3_sample" / "splits" / "vi_to_en_valid_20.jsonl",
        REPO_ROOT / "data" / "phase3_sample" / "splits" / "en_to_vi_valid_20.jsonl",
        REPO_ROOT / "data" / "eval" / "general_validation_locked.jsonl",
        REPO_ROOT / "data" / "eval" / "general_blind_test_locked.jsonl",
        REPO_ROOT / "data" / "eval" / "medical_safety_mt.jsonl",
    ]
    for pf in protected_files:
        if not pf.exists():
            continue
        for line in pf.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            for k in ("vi", "en_ref", "en", "vi_ref", "source_text", "target_text"):
                if r.get(k):
                    protected_norms.add(_norm(str(r[k])))

    # 2. Build the 360 scenario records and verify zero overlap with protected validation sets
    scenario_rows: list[dict[str, Any]] = []
    seen_vi: set[str] = set()
    seen_en: set[str] = set()
    idx = 1
    for fw_name, pairs in SCENARIO_FRAMEWORKS.items():
        for vi, en in pairs:
            n_vi = _norm(vi)
            n_en = _norm(en)
            if n_vi in protected_norms or n_en in protected_norms:
                raise ValueError(f"Contamination detected against protected validation set: {vi} | {en}")
            if n_vi in seen_vi or n_en in seen_en:
                continue
            seen_vi.add(n_vi)
            seen_en.add(n_en)
            scenario_rows.append(
                {
                    "id": f"SCEN-{idx:04d}",
                    "framework": fw_name,
                    "vi": vi,
                    "en": en,
                    "vi_words": len(vi.split()),
                    "en_words": len(en.split()),
                }
            )
            idx += 1

    scen_path = out_dir / "bidirectional_scenarios_360.jsonl"
    scen_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in scenario_rows) + "\n",
        encoding="utf-8",
    )
    print(f"Saved {len(scenario_rows)} decontaminated scenario pairs to {scen_path.relative_to(REPO_ROOT)}")

    # 3. Build complete Bidirectional MT Training Manifest:
    #    - vi_to_en_train_80 (80 rows x 2 directions = 160)
    #    - en_to_vi_train_80 (80 rows x 2 directions = 160)
    #    - bidirectional_scenarios_360 (360 rows x 2 directions = 720)
    #    - clinical & general rehearsal from mt--general-mixture-train.jsonl (240 rows x 2 directions = 480)
    ve_train_80 = [
        json.loads(line)
        for line in (REPO_ROOT / "data" / "phase3_sample" / "splits" / "vi_to_en_train_80.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    ev_train_80 = [
        json.loads(line)
        for line in (REPO_ROOT / "data" / "phase3_sample" / "splits" / "en_to_vi_train_80.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    bidir_train: list[dict[str, Any]] = []
    for r in ve_train_80:
        bidir_train.append(
            {
                "id": f"{r['id']}-VI2EN",
                "source_lang": "vie_Latn",
                "target_lang": "eng_Latn",
                "direction": "vi_to_en",
                "source_text": r["vi"],
                "target_text": r["en_ref"],
                "domain": "official_ve_train_80",
                "weight": 2.0,
            }
        )
        bidir_train.append(
            {
                "id": f"{r['id']}-EN2VI",
                "source_lang": "eng_Latn",
                "target_lang": "vie_Latn",
                "direction": "en_to_vi",
                "source_text": r["en_ref"],
                "target_text": r["vi"],
                "domain": "official_ve_train_80_reverse",
                "weight": 1.5,
            }
        )

    for r in ev_train_80:
        bidir_train.append(
            {
                "id": f"{r['id']}-EN2VI",
                "source_lang": "eng_Latn",
                "target_lang": "vie_Latn",
                "direction": "en_to_vi",
                "source_text": r["en"],
                "target_text": r["vi_ref"],
                "domain": "official_ev_train_80",
                "weight": 2.0,
            }
        )
        bidir_train.append(
            {
                "id": f"{r['id']}-VI2EN",
                "source_lang": "vie_Latn",
                "target_lang": "eng_Latn",
                "direction": "vi_to_en",
                "source_text": r["vi_ref"],
                "target_text": r["en"],
                "domain": "official_ev_train_80_reverse",
                "weight": 1.5,
            }
        )

    # Scenario pairs held out by scripts/build_instyle_dev_split.py stay out of training.
    instyle_dev_path = REPO_ROOT / "data" / "eval" / "instyle_dev_scenarios.jsonl"
    instyle_dev_ids: set[str] = set()
    if instyle_dev_path.exists():
        instyle_dev_ids = {
            json.loads(line)["scenario_id"]
            for line in instyle_dev_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
    for r in scenario_rows:
        if r["id"] in instyle_dev_ids:
            continue
        bidir_train.append(
            {
                "id": f"{r['id']}-VI2EN",
                "source_lang": "vie_Latn",
                "target_lang": "eng_Latn",
                "direction": "vi_to_en",
                "source_text": r["vi"],
                "target_text": r["en"],
                "domain": r["framework"],
                "weight": 1.5,
            }
        )
        bidir_train.append(
            {
                "id": f"{r['id']}-EN2VI",
                "source_lang": "eng_Latn",
                "target_lang": "vie_Latn",
                "direction": "en_to_vi",
                "source_text": r["en"],
                "target_text": r["vi"],
                "domain": r["framework"],
                "weight": 1.5,
            }
        )

    # Add decontaminated rehearsal pairs from mt--general-mixture-train.jsonl (clinical + short conversational)
    gen_mix_path = REPO_ROOT / "data" / "processed" / "manifests" / "mt--general-mixture-train.jsonl"
    if gen_mix_path.exists():
        added_rehearsal = 0
        for line in gen_mix_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            vi_t = str(row.get("source_text", "")).strip()
            en_t = str(row.get("target_text", "")).strip()
            if not vi_t or not en_t:
                continue
            if _norm(vi_t) in protected_norms or _norm(en_t) in protected_norms:
                continue
            if _norm(vi_t) in seen_vi or _norm(en_t) in seen_en:
                continue
            ds = str(row.get("source_dataset", ""))
            if "clinical" in ds or "terminology" in ds or added_rehearsal < 200:
                bidir_train.append(
                    {
                        "id": f"REH-{added_rehearsal+1:04d}-VI2EN",
                        "source_lang": "vie_Latn",
                        "target_lang": "eng_Latn",
                        "direction": "vi_to_en",
                        "source_text": vi_t,
                        "target_text": en_t,
                        "domain": ds or "rehearsal",
                        "weight": 1.0,
                    }
                )
                bidir_train.append(
                    {
                        "id": f"REH-{added_rehearsal+1:04d}-EN2VI",
                        "source_lang": "eng_Latn",
                        "target_lang": "vie_Latn",
                        "direction": "en_to_vi",
                        "source_text": en_t,
                        "target_text": vi_t,
                        "domain": ds or "rehearsal",
                        "weight": 1.0,
                    }
                )
                added_rehearsal += 1
                if added_rehearsal >= 200:
                    break

    train_manifest_path = out_dir / "mt_bidirectional_expanded_train.jsonl"
    train_manifest_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in bidir_train) + "\n",
        encoding="utf-8",
    )
    print(f"Saved {len(bidir_train)} bidirectional training records to {train_manifest_path.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
